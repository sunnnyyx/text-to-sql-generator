-- Docker runs this script only when it initializes a new data directory.
CREATE ROLE app_reader LOGIN PASSWORD 'app_reader_password';
CREATE TABLE customers (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    email text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE orders (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (id),
    amount numeric(12, 2) NOT NULL,
    order_date date NOT NULL
);

INSERT INTO customers (name) VALUES ('Demo customer A'), ('Demo customer B'), ('Demo customer C');
INSERT INTO orders (customer_id, amount, order_date) VALUES
    (1, 40.00, '2026-01-15'), (1, 70.00, '2026-01-17'), (2, 105.00, '2026-02-03');

GRANT USAGE ON SCHEMA public TO app_reader;
GRANT SELECT (id, name, created_at) ON customers TO app_reader;
GRANT SELECT ON orders TO app_reader;
ALTER ROLE app_reader SET default_transaction_read_only = on;
