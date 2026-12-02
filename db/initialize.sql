\set ON_ERROR_STOP on
BEGIN;
SELECT pg_advisory_xact_lock(723125402);
SELECT to_regclass('public.customers') IS NULL AS fresh \gset
\if :fresh
\ir schema.sql
\ir demo.sql
\endif
COMMIT;
