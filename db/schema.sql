CREATE TABLE customers (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL CHECK (length(trim(name)) > 0), phone text, notes text
);
CREATE TABLE compositions (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL CHECK (length(trim(name)) > 0), category text NOT NULL,
 palette text NOT NULL DEFAULT 'rose', description text
);
CREATE TABLE florists (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL CHECK (length(trim(name)) > 0), specialty text
);
CREATE TABLE suppliers (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name text NOT NULL CHECK (length(trim(name)) > 0), contact_name text, phone text
);
CREATE TABLE orders (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 reference text NOT NULL UNIQUE CHECK(length(trim(reference)) > 0),
 customer_id bigint NOT NULL REFERENCES customers,
 composition_id bigint NOT NULL REFERENCES compositions,
 florist_id bigint REFERENCES florists,
 brief text NOT NULL CHECK(length(trim(brief)) > 0),
 status text NOT NULL DEFAULT 'принят' CHECK(status IN ('принят','эскиз','согласование','сборка','ждём цветы','готов','выдан')),
 received_at timestamptz NOT NULL DEFAULT now(),
 promised_at timestamptz, released_at timestamptz,
 version integer NOT NULL DEFAULT 1,
 CHECK(promised_at >= received_at), CHECK(released_at >= received_at),
 CHECK((released_at IS NOT NULL) = (status = 'выдан'))
);
CREATE TABLE order_items (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 order_id bigint NOT NULL REFERENCES orders,
 kind text NOT NULL CHECK(kind IN ('работа','материал')),
 description text NOT NULL CHECK(length(trim(description)) > 0),
 quantity numeric(10,2) NOT NULL CHECK(quantity > 0),
 unit text NOT NULL DEFAULT 'шт.' CHECK(length(trim(unit)) > 0),
 unit_price numeric(12,2) NOT NULL CHECK(unit_price >= 0),
 supplier_id bigint REFERENCES suppliers,
 supply_status text CHECK(supply_status IN ('к заказу','заказан','получен')),
 expected_at timestamptz,
 CHECK(kind = 'материал' OR (supplier_id IS NULL AND supply_status IS NULL AND expected_at IS NULL))
);
CREATE INDEX orders_customer_history ON orders(customer_id, received_at DESC);
CREATE INDEX orders_active_deadline ON orders(promised_at) WHERE released_at IS NULL;
CREATE INDEX order_items_order ON order_items(order_id);
CREATE VIEW order_totals AS
 SELECT o.id AS order_id, coalesce(sum(round(i.quantity*i.unit_price,2)),0) AS total
 FROM orders o LEFT JOIN order_items i ON i.order_id=o.id GROUP BY o.id;
CREATE VIEW studio_orders AS
 SELECT o.*, c.name AS customer,c.phone, p.name AS composition,p.palette,p.category,
 f.name AS florist,t.total,
 (o.released_at IS NULL AND coalesce(o.promised_at < now(),false)) AS overdue,
 (SELECT count(*) FROM order_items i WHERE i.order_id=o.id AND i.supply_status IN ('к заказу','заказан')) AS pending_count
 FROM orders o JOIN customers c ON c.id=o.customer_id
 JOIN compositions p ON p.id=o.composition_id LEFT JOIN florists f ON f.id=o.florist_id
 JOIN order_totals t ON t.order_id=o.id;
