"""Local flower studio: HTTP gateway and three PostgreSQL services."""
import json
import os
import sys
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import partial
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

PORTS = {'web': 8180, 'directory': 8181, 'orders': 8182, 'dashboard': 8183}
FIELDS = {'customers': ('name', 'phone', 'notes'),
          'compositions': ('name', 'category', 'palette', 'description'),
          'florists': ('name', 'specialty'), 'suppliers': ('name', 'contact_name', 'phone')}
STAGES = ('принят', 'эскиз', 'согласование', 'сборка', 'ждём цветы', 'готов', 'выдан')
PAGES = ('/', '/orders', '/compositions', '/customers', '/florists', '/suppliers')


class ApiError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def require(data, fields):
    if any(data.get(k) is None or not str(data[k]).strip() for k in fields):
        raise ApiError(400, 'Заполните обязательные поля')


def validate(data):
    result = {}
    for key, value in data.items():
        if isinstance(value, (dict, list, bool)):
            raise ApiError(400, 'Неверный формат поля')
        if isinstance(value, str):
            value = value.strip() or None
            if value and len(value) > 2000:
                raise ApiError(400, 'Поле слишком длинное: максимум 2000 символов')
        if value is not None and key in ('quantity', 'unit_price'):
            try:
                number = Decimal(str(value))
                if not number.is_finite() or number < 0 or (key == 'quantity' and number == 0):
                    raise ValueError()
                if number.as_tuple().exponent < -2:
                    raise ValueError()
            except (InvalidOperation, ValueError):
                raise ApiError(400, 'Количество больше нуля, цена от нуля; не более двух знаков после запятой')
        if value is not None and key in ('promised_at', 'expected_at'):
            try:
                moment = datetime.fromisoformat(str(value))
                if moment.tzinfo is None:
                    raise ValueError()
            except ValueError:
                raise ApiError(400, 'Укажите дату и время с часовым поясом')
        result[key] = value
    return result


def lock_order(db, key, data):
    order = db.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (key,)).fetchone()
    if not order:
        raise ApiError(404, 'Заказ не найден')
    if order['released_at']:
        raise ApiError(409, 'Выданный заказ закрыт для изменений')
    if str(data.get('version')) != str(order['version']):
        raise ApiError(409, 'Заказ уже изменён. Закройте карточку и откройте её заново')
    return order


def dispatch(db, service, method, path, data):
    if method == 'POST':
        data = validate(data)
    resource, *rest = path.removeprefix('/api/').split('/')
    if service == 'directory' and resource in FIELDS and not rest:
        if method == 'GET':
            return db.execute(f'SELECT * FROM {resource} ORDER BY id DESC').fetchall()
        require(data, ('name', 'category') if resource == 'compositions' else ('name',))
        if resource == 'compositions':
            data['palette'] = data.get('palette') or 'rose'
            if data['palette'] not in ('rose', 'sage', 'amber', 'lilac'):
                raise ApiError(400, 'Неизвестная палитра')
        columns = FIELDS[resource]
        return db.execute(f"INSERT INTO {resource} ({','.join(columns)}) VALUES ({','.join(['%s']*len(columns))}) RETURNING id",
                          [data.get(k) for k in columns]).fetchone()
    if service == 'dashboard' and resource == 'dashboard' and not rest and method == 'GET':
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        rows = db.execute('SELECT * FROM studio_orders WHERE released_at IS NULL ORDER BY overdue DESC,promised_at NULLS LAST,id').fetchall()
        return {'orders': rows, 'summary': {
            'active': len(rows), 'waiting': sum(r['status'] == 'ждём цветы' for r in rows),
            'ready': sum(r['status'] == 'готов' for r in rows), 'overdue': sum(r['overdue'] for r in rows)}}
    if service == 'orders' and resource == 'orders':
        if not rest:
            if method == 'GET':
                return db.execute('SELECT * FROM studio_orders ORDER BY received_at DESC,id DESC').fetchall()
            require(data, ('customer_id', 'composition_id', 'brief'))
            reference = data.get('reference') or 'FL-' + uuid.uuid4().hex[:10].upper()
            return db.execute('''INSERT INTO orders(reference,customer_id,composition_id,florist_id,brief,promised_at)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id''',
                [reference] + [data.get(k) for k in ('customer_id','composition_id','florist_id','brief','promised_at')]).fetchone()
        if rest[0].isdigit():
            key = int(rest[0])
            if method == 'GET' and len(rest) == 1:
                order = db.execute('SELECT * FROM studio_orders WHERE id=%s', (key,)).fetchone()
                if not order:
                    raise ApiError(404, 'Заказ не найден')
                order['items'] = db.execute('''SELECT i.*,s.name AS supplier FROM order_items i
                    LEFT JOIN suppliers s ON s.id=i.supplier_id WHERE order_id=%s ORDER BY i.id''', (key,)).fetchall()
                return order
            if method == 'POST' and rest[1:] in (['stage'], ['items'], ['receive']):
                lock_order(db, key, data)
                if rest[1] == 'stage':
                    if data.get('status') not in STAGES:
                        raise ApiError(400, 'Неизвестный этап')
                    if data['status'] == 'выдан' and db.execute("SELECT 1 FROM order_items WHERE order_id=%s AND supply_status IN ('к заказу','заказан')", (key,)).fetchone():
                        raise ApiError(409, 'Сначала отметьте получение всех ожидаемых материалов')
                    return db.execute('''UPDATE orders SET status=%s,florist_id=%s,promised_at=%s,
                        released_at=CASE WHEN %s='выдан' THEN now() END,version=version+1 WHERE id=%s RETURNING id''',
                        (data['status'], data.get('florist_id'), data.get('promised_at'), data['status'], key)).fetchone()
                if rest[1] == 'items':
                    require(data, ('kind','description','quantity','unit_price','unit'))
                    if data['kind'] not in ('работа','материал'):
                        raise ApiError(400, 'Неизвестный тип позиции')
                    if data['kind'] == 'работа':
                        for k in ('supplier_id','supply_status','expected_at'):
                            data[k] = None
                    result = db.execute('''INSERT INTO order_items(order_id,kind,description,quantity,unit_price,unit,supplier_id,supply_status,expected_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
                        [key] + [data.get(k) for k in ('kind','description','quantity','unit_price','unit','supplier_id','supply_status','expected_at')]).fetchone()
                else:
                    result = db.execute("UPDATE order_items SET supply_status='получен' WHERE id=%s AND order_id=%s AND supply_status IN ('к заказу','заказан') RETURNING id", (data.get('item_id'),key)).fetchone()
                    if not result:
                        raise ApiError(404, 'Ожидаемый материал не найден')
                db.execute('UPDATE orders SET version=version+1 WHERE id=%s', (key,))
                return result
    raise ApiError(404, 'Операция не найдена')


def read_json(handler):
    try:
        size = int(handler.headers.get('Content-Length', 0))
    except ValueError:
        raise ApiError(400, 'Неверная длина запроса')
    if not 0 <= size <= 65536:
        raise ApiError(413, 'Слишком большой запрос')
    if handler.command == 'POST' and handler.headers.get_content_type() != 'application/json':
        raise ApiError(415, 'Ожидается JSON')
    try:
        data = json.loads(handler.rfile.read(size)) if size else {}
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, 'Неверный JSON')
    if not isinstance(data, dict):
        raise ApiError(400, 'Ожидается объект JSON')
    return data


class API(BaseHTTPRequestHandler):
    def handle_api(self):
        try:
            data = read_json(self)
            with pool.connection() as db:
                result = dispatch(db, role, self.command, urlsplit(self.path).path, data)
            status = 200
        except ApiError as error:
            status, result = error.status, {'error': str(error)}
        except psycopg.errors.UniqueViolation:
            status, result = 409, {'error': 'Заказ с таким номером уже существует'}
        except (ValueError, psycopg.DataError, psycopg.IntegrityError):
            status, result = 400, {'error': 'Проверьте значения полей, даты и связанные записи'}
        except Exception:
            self.log_error('Database request failed')
            status, result = 503, {'error': 'Сервис временно недоступен'}
        body = json.dumps(result, default=str, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    do_GET = do_POST = handle_api


class Gateway(SimpleHTTPRequestHandler):
    def proxy(self):
        path = urlsplit(self.path).path
        if self.command == 'POST' and self.headers.get('Host') not in ('localhost:8180', '127.0.0.1:8180'):
            return self.send_error(403)
        if not path.startswith('/api/'):
            if self.command != 'GET':
                return self.send_error(405)
            if path in PAGES:
                self.path = '/index.html'
            return super().do_GET()
        target = path.split('/')[2]
        target = 'directory' if target in FIELDS else target
        if target not in ('directory','orders','dashboard'):
            return self.send_error(404)
        conn = HTTPConnection('127.0.0.1', PORTS[target], timeout=8)
        try:
            size = int(self.headers.get('Content-Length',0))
            if not 0 <= size <= 65536:
                return self.send_error(413)
            conn.request(self.command, self.path, self.rfile.read(size), {'Content-Type': self.headers.get('Content-Type','application/json')})
            response = conn.getresponse()
            body = response.read()
            self.send_response(response.status)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ValueError:
            self.send_error(400)
        except OSError:
            self.send_error(503)
        finally:
            conn.close()
    do_GET = do_POST = proxy


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in PORTS:
        sys.exit('Usage: python server.py web|directory|orders|dashboard')
    role = sys.argv[1]
    handler = partial(Gateway, directory=str(Path(__file__).parent / 'web'))
    if role != 'web':
        pool = ConnectionPool(os.environ.get('DATABASE_URL','dbname=lepetok_studio'), min_size=1, max_size=5,
                              kwargs={'row_factory':dict_row}, timeout=4)
        pool.wait(timeout=8)
        handler = API
    print(f'{role}: http://localhost:{PORTS[role]}', flush=True)
    ThreadingHTTPServer(('127.0.0.1',PORTS[role]), handler).serve_forever()
