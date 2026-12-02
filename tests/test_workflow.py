"""Business checks in a temporary PostgreSQL schema; demo data stays untouched."""
import os
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg
from psycopg.rows import dict_row
from server import ApiError, dispatch
ROOT = Path(__file__).resolve().parents[1]
DSN = os.environ.get('DATABASE_URL', f'host={ROOT}/.runtime/socket port=55432 dbname=lepetok_studio')

class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = 'test_' + uuid.uuid4().hex
        cls.db = psycopg.connect(DSN, row_factory=dict_row)
        cls.db.execute(f'CREATE SCHEMA {cls.schema}')
        cls.db.execute(f'SET search_path TO {cls.schema}')
        cls.db.execute((ROOT / 'db/schema.sql').read_text())
        cls.db.commit()
    @classmethod
    def tearDownClass(cls):
        cls.db.rollback()
        cls.db.execute('SET search_path TO public')
        cls.db.execute(f'DROP SCHEMA {cls.schema} CASCADE')
        cls.db.commit()
        cls.db.close()
    def setUp(self):
        self.db.execute(f'SET search_path TO {self.schema}')
        self.customer = self.call('directory','POST','customers',{'name':'Тестовый клиент'})['id']
        self.composition = self.call('directory','POST','compositions',{'name':'Тестовый букет','category':'Авторский'})['id']
        self.florist = self.call('directory','POST','florists',{'name':'Флорист'})['id']
        self.order = self.call('orders','POST','orders',{'customer_id':self.customer,'composition_id':self.composition,'brief':'Без лилий'})['id']
    def tearDown(self):
        self.db.rollback()
    def call(self,service,method,path,data=None):
        return dispatch(self.db,service,method,'/api/'+path,data or {})
    def read(self):
        return self.call('orders','GET',f'orders/{self.order}')
    def change(self,stage,version=None):
        return self.call('orders','POST',f'orders/{self.order}/stage',{'status':stage,'version':version or self.read()['version'],'florist_id':self.florist})
    def item(self,**overrides):
        data={'kind':'материал','description':'Розы','quantity':'2','unit_price':'15','unit':'шт.','version':self.read()['version']}
        data.update(overrides)
        return self.call('orders','POST',f'orders/{self.order}/items',data)
    def test_price_and_history_survive_release(self):
        self.item(kind='работа',description='Сборка',quantity='1',unit_price='40')
        self.item()
        self.assertEqual(self.read()['total'],Decimal('70'))
        self.change('готов')
        self.assertIsNone(self.read()['released_at'])
        self.change('выдан')
        self.assertIsNotNone(self.read()['released_at'])
        self.assertEqual(len(self.read()['items']),2)
        self.assertEqual(self.read()['customer_id'],self.customer)
    def test_closed_order_is_immutable(self):
        self.change('выдан')
        for action in (lambda:self.change('сборка'),lambda:self.item()):
            with self.assertRaises(ApiError) as error: action()
            self.assertEqual(error.exception.status,409)
    def test_pending_material_blocks_release_then_can_be_received(self):
        item=self.item(supply_status='заказан')['id']
        self.change('ждём цветы')
        self.assertEqual(self.read()['pending_count'],1)
        with self.assertRaises(ApiError): self.change('выдан')
        self.call('orders','POST',f'orders/{self.order}/receive',{'item_id':item,'version':self.read()['version']})
        self.assertEqual(self.read()['pending_count'],0)
        self.change('выдан')
    def test_stale_version_does_not_overwrite_new_stage(self):
        version=self.read()['version']
        self.change('эскиз',version)
        with self.assertRaises(ApiError) as error: self.change('сборка',version)
        self.assertEqual(error.exception.status,409)
        self.assertEqual(self.read()['status'],'эскиз')
    def test_invalid_quantity_price_and_dates(self):
        for changes in ({'quantity':'0'},{'quantity':'-1'},{'unit_price':'-2'},{'unit_price':'NaN'},{'quantity':'Infinity'},{'unit_price':'1.001'},{'expected_at':'2026-12-01T10:00'}):
            with self.subTest(changes=changes),self.assertRaises(ApiError): self.item(**changes)
        self.assertEqual(self.read()['total'],0)
    def test_duplicate_reference_rejected_by_database(self):
        with self.assertRaises(psycopg.errors.UniqueViolation):
            self.call('orders','POST','orders',{'reference':self.read()['reference'],'customer_id':self.customer,'composition_id':self.composition,'brief':'Дубль'})
    def test_unknown_customer_rejected(self):
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.call('orders','POST','orders',{'customer_id':999999,'composition_id':self.composition,'brief':'Тест'})
    def test_missing_order_and_empty_names(self):
        with self.assertRaises(ApiError) as error: self.call('orders','GET','orders/999999')
        self.assertEqual(error.exception.status,404)
        with self.assertRaises(ApiError): self.call('directory','POST','customers',{'name':'   '})
    def test_two_operators_only_one_version_wins(self):
        self.db.commit()
        order_id,schema=self.order,self.schema
        def update(stage):
            with psycopg.connect(DSN,row_factory=dict_row) as db:
                db.execute(f'SET search_path TO {schema}')
                try:
                    dispatch(db,'orders','POST',f'/api/orders/{order_id}/stage',{'status':stage,'version':1})
                    return 'saved'
                except ApiError as error: return error.status
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(update,['эскиз','сборка']))
        self.assertCountEqual(results,['saved',409])
    def test_dashboard_counts_and_ready_remains_active(self):
        self.change('готов')
        self.db.commit()
        self.db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        result=self.call('dashboard','GET','dashboard')
        self.assertEqual(result['summary']['active'],len(result['orders']))
        self.assertTrue(any(o['id']==self.order for o in result['orders']))
        self.assertGreaterEqual(result['summary']['ready'],1)
if __name__=='__main__': unittest.main(verbosity=2)
