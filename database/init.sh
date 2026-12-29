#!/bin/sh
# PostgreSQL runs this file only when the data volume is empty.
psql -X --username postgres --dbname orders -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;
CREATE TABLE public.orders (
    id integer PRIMARY KEY,
    amount_cents integer NOT NULL CHECK (amount_cents > 0)
);
INSERT INTO public.orders VALUES (1, 4200), (2, 5800), (3, 2500);
DO $$
BEGIN
    EXECUTE format('CREATE ROLE reader LOGIN PASSWORD %L',
                   rtrim(pg_read_file('/run/til/reader'), E'\n'));
END $$;
REVOKE ALL ON DATABASE orders FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE orders TO reader;
GRANT USAGE ON SCHEMA public TO reader;
GRANT SELECT ON public.orders TO reader;
ALTER ROLE reader SET default_transaction_read_only = on;
COMMIT;
SQL
