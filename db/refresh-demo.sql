BEGIN;
UPDATE orders SET promised_at=greatest(now()+(id-3)*interval '2 hours',received_at),version=version+1
WHERE id BETWEEN 1 AND 12 AND reference='FL-'||lpad(id::text,4,'0') AND released_at IS NULL;
UPDATE order_items i SET expected_at=now()+interval '3 hours'
FROM orders o WHERE i.order_id=o.id AND o.id BETWEEN 1 AND 12
AND o.reference='FL-'||lpad(o.id::text,4,'0') AND o.released_at IS NULL
AND i.supply_status IN ('к заказу','заказан');
COMMIT;
