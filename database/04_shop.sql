-- The second sample database: a small online shop, kept in its own PostgreSQL schema.
-- One order is for one product, so totals per customer, city or category never count an order twice.
-- Varun has never ordered, the Wall Clock has never sold, and Leela has no city.
DROP SCHEMA IF EXISTS shop CASCADE;
CREATE SCHEMA shop;

CREATE TABLE shop.customers (
    customer_id   integer PRIMARY KEY,
    customer_name text NOT NULL UNIQUE,
    city          text
);

CREATE TABLE shop.products (
    product_id   integer PRIMARY KEY,
    product_name text NOT NULL UNIQUE,
    category     text NOT NULL,
    price        integer NOT NULL CHECK (price >= 0),
    stock        integer NOT NULL CHECK (stock >= 0)
);

CREATE TABLE shop.orders (
    order_id    integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES shop.customers (customer_id),
    product_id  integer NOT NULL REFERENCES shop.products (product_id),
    quantity    integer NOT NULL CHECK (quantity > 0),
    amount      integer NOT NULL CHECK (amount >= 0), -- price x quantity
    order_date  date NOT NULL,
    status      text NOT NULL
);

INSERT INTO shop.customers VALUES
    (1, 'Asha', 'Mumbai'),
    (2, 'Rohan', 'Delhi'),
    (3, 'Meera', 'Bengaluru'),
    (4, 'Kabir', 'Pune'),
    (5, 'Divya', 'Mumbai'),
    (6, 'Arjun', 'Delhi'),
    (7, 'Isha', 'Bengaluru'),
    (8, 'Nikhil', 'Mumbai'),
    (9, 'Tara', 'Pune'),
    (10, 'Farhan', 'Delhi'),
    (11, 'Leela', NULL),
    (12, 'Varun', 'Chennai');

INSERT INTO shop.products VALUES
    (1, 'Headphones', 'Electronics', 2500, 40),
    (2, 'Keyboard', 'Electronics', 1800, 25),
    (3, 'Webcam', 'Electronics', 3200, 8),
    (4, 'Power Bank', 'Electronics', 1500, 60),
    (5, 'Kettle', 'Kitchen', 1400, 18),
    (6, 'Frying Pan', 'Kitchen', 1100, 30),
    (7, 'Lunch Box', 'Kitchen', 450, 75),
    (8, 'Notebook', 'Stationery', 120, 200),
    (9, 'Fountain Pen', 'Stationery', 650, 35),
    (10, 'Desk Lamp', 'Home', 1250, 15),
    (11, 'Cushion', 'Home', 550, 50),
    (12, 'Wall Clock', 'Home', 900, 0);

INSERT INTO shop.orders VALUES
    (1, 2, 2, 2, 3600, '2026-01-04', 'Delivered'),
    (2, 1, 7, 3, 1350, '2026-01-10', 'Delivered'),
    (3, 1, 5, 1, 1400, '2026-01-12', 'Shipped'),
    (4, 1, 7, 5, 2250, '2026-01-17', 'Cancelled'),
    (5, 5, 5, 5, 7000, '2026-01-19', 'Delivered'),
    (6, 9, 4, 1, 1500, '2026-01-25', 'Delivered'),
    (7, 2, 9, 1, 650, '2026-01-31', 'Cancelled'),
    (8, 6, 4, 2, 3000, '2026-02-06', 'Delivered'),
    (9, 1, 2, 2, 3600, '2026-02-12', 'Delivered'),
    (10, 4, 11, 1, 550, '2026-02-16', 'Delivered'),
    (11, 7, 3, 2, 6400, '2026-02-19', 'Shipped'),
    (12, 9, 8, 1, 120, '2026-02-24', 'Delivered'),
    (13, 4, 2, 1, 1800, '2026-02-26', 'Shipped'),
    (14, 1, 8, 3, 360, '2026-03-03', 'Cancelled'),
    (15, 3, 4, 1, 1500, '2026-03-07', 'Shipped'),
    (16, 8, 11, 1, 550, '2026-03-09', 'Delivered'),
    (17, 7, 4, 2, 3000, '2026-03-11', 'Shipped'),
    (18, 7, 10, 1, 1250, '2026-03-15', 'Shipped'),
    (19, 1, 1, 1, 2500, '2026-03-19', 'Delivered'),
    (20, 7, 5, 5, 7000, '2026-03-22', 'Shipped'),
    (21, 1, 5, 1, 1400, '2026-03-24', 'Delivered'),
    (22, 9, 4, 1, 1500, '2026-03-29', 'Delivered'),
    (23, 10, 2, 1, 1800, '2026-04-03', 'Delivered'),
    (24, 1, 9, 1, 650, '2026-04-06', 'Delivered'),
    (25, 1, 7, 2, 900, '2026-04-08', 'Delivered'),
    (26, 6, 6, 2, 2200, '2026-04-11', 'Delivered'),
    (27, 9, 8, 3, 360, '2026-04-16', 'Shipped'),
    (28, 3, 5, 1, 1400, '2026-04-21', 'Delivered'),
    (29, 2, 11, 1, 550, '2026-04-23', 'Delivered'),
    (30, 5, 1, 2, 5000, '2026-04-27', 'Shipped'),
    (31, 10, 7, 1, 450, '2026-04-29', 'Delivered'),
    (32, 3, 7, 5, 2250, '2026-05-05', 'Cancelled'),
    (33, 4, 1, 1, 2500, '2026-05-09', 'Shipped'),
    (34, 4, 1, 1, 2500, '2026-05-14', 'Delivered'),
    (35, 4, 8, 2, 240, '2026-05-18', 'Delivered'),
    (36, 3, 8, 3, 360, '2026-05-24', 'Shipped'),
    (37, 11, 10, 2, 2500, '2026-05-28', 'Delivered'),
    (38, 3, 2, 3, 5400, '2026-06-03', 'Shipped'),
    (39, 7, 4, 1, 1500, '2026-06-09', 'Delivered'),
    (40, 8, 8, 1, 120, '2026-06-12', 'Shipped'),
    (41, 3, 1, 1, 2500, '2026-06-17', 'Delivered'),
    (42, 2, 8, 5, 600, '2026-06-22', 'Shipped'),
    (43, 10, 4, 1, 1500, '2026-06-26', 'Delivered'),
    (44, 2, 2, 2, 3600, '2026-07-01', 'Cancelled'),
    (45, 4, 8, 3, 360, '2026-07-03', 'Delivered'),
    (46, 9, 8, 3, 360, '2026-07-05', 'Shipped'),
    (47, 3, 7, 1, 450, '2026-07-08', 'Delivered'),
    (48, 3, 11, 2, 1100, '2026-07-13', 'Delivered'),
    (49, 1, 7, 1, 450, '2026-07-16', 'Delivered'),
    (50, 8, 11, 2, 1100, '2026-07-22', 'Delivered'),
    (51, 5, 1, 1, 2500, '2026-07-25', 'Delivered'),
    (52, 7, 2, 5, 9000, '2026-07-31', 'Delivered'),
    (53, 1, 2, 2, 3600, '2026-08-03', 'Cancelled'),
    (54, 2, 5, 1, 1400, '2026-08-07', 'Delivered'),
    (55, 6, 9, 2, 1300, '2026-08-12', 'Shipped'),
    (56, 5, 6, 1, 1100, '2026-08-15', 'Shipped'),
    (57, 5, 8, 1, 120, '2026-08-18', 'Delivered'),
    (58, 5, 1, 1, 2500, '2026-08-23', 'Shipped'),
    (59, 5, 8, 1, 120, '2026-08-29', 'Shipped'),
    (60, 2, 4, 3, 4500, '2026-08-31', 'Shipped');

GRANT USAGE ON SCHEMA shop TO intelliquery_reader;
GRANT SELECT ON shop.customers, shop.products, shop.orders TO intelliquery_reader;
