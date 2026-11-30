CREATE TABLE IF NOT EXISTS orders (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL,
    number_of_items INTEGER DEFAULT 0,
    total_amount NUMERIC(10,2),
    created_at  TIMESTAMP DEFAULT NOW()
);