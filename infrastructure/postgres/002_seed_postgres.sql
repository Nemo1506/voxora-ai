-- Voxora AI — PostgreSQL Demo Seed (002_seed_postgres.sql)
-- Matches the NovaMart Retail e-commerce live demo scenarios.

INSERT INTO users (id, tenant_id, name, email, password_hash, role) VALUES
    ('11111111-1111-1111-1111-111111111101', 'novamart', 'Aarav Mehta', 'admin@novamart.com', 'pbkdf2:replace-with-runtime-hash', 'admin'),
    ('11111111-1111-1111-1111-111111111102', 'novamart', 'Marcus Chen', 'agent@novamart.com', 'pbkdf2:replace-with-runtime-hash', 'agent'),
    ('11111111-1111-1111-1111-111111111103', 'novamart', 'Maya Sharma', 'maya.sharma@gmail.com', 'pbkdf2:replace-with-runtime-hash', 'customer'),
    ('11111111-1111-1111-1111-111111111104', 'novamart', 'Rohan Kapoor', 'rohan.kapoor@gmail.com', 'pbkdf2:replace-with-runtime-hash', 'customer')
ON CONFLICT (email) DO NOTHING;

INSERT INTO customers (id, tenant_id, user_id, full_name, email, phone, phone_last4, customer_reference, verification_pin_hash, loyalty_tier, default_address) VALUES
    ('22222222-2222-2222-2222-222222222101', 'novamart', '11111111-1111-1111-1111-111111111103', 'Maya Sharma', 'maya.sharma@gmail.com', '+91-98450-17319', '7319', 'CUST-1001', 'pbkdf2:pin-4821', 'gold', '221 MG Road, Bengaluru 560001'),
    ('22222222-2222-2222-2222-222222222102', 'novamart', '11111111-1111-1111-1111-111111111104', 'Rohan Kapoor', 'rohan.kapoor@gmail.com', '+91-98200-45520', '5520', 'CUST-1002', 'pbkdf2:pin-9104', 'silver', '48 Park Street, Mumbai 400016')
ON CONFLICT (customer_reference) DO NOTHING;

INSERT INTO orders (tenant_id, customer_id, order_number, product_name, category, amount_usd, status, carrier, tracking_number, estimated_delivery, delivery_address) VALUES
    ('novamart', '22222222-2222-2222-2222-222222222101', 'ORD-88421', 'NovaBook Pro 14 Laptop (M3 / 16GB / 512GB)', 'laptop', 1299.00, 'processing', 'BlueDart Express', 'BD-99482104IN', CURRENT_DATE + INTERVAL '2 days', '221 MG Road, Bengaluru 560001'),
    ('novamart', '22222222-2222-2222-2222-222222222102', 'ORD-88109', 'AeroSlim 15 Gaming Laptop (RTX 4060)', 'laptop', 1549.00, 'shipped', 'FedEx Priority', 'FX-771294801', CURRENT_DATE + INTERVAL '1 day', '48 Park Street, Mumbai 400016')
ON CONFLICT (order_number) DO NOTHING;
