-- Where uploaded tables live. Safe to run again: it never touches tables that are already there.
-- The loader role can only work inside this schema. The web app still reads through intelliquery_reader.
-- The password is for the local sandbox; change it here and as LOADER_PASSWORD in backend/.env.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'intelliquery_loader') THEN
        CREATE ROLE intelliquery_loader LOGIN PASSWORD 'loader_local_only';
    END IF;
END $$;

ALTER ROLE intelliquery_loader NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 5;
ALTER ROLE intelliquery_loader SET statement_timeout = '30s';
GRANT CONNECT ON DATABASE intelliquery TO intelliquery_loader;
CREATE SCHEMA IF NOT EXISTS mydata AUTHORIZATION intelliquery_loader;
GRANT USAGE ON SCHEMA mydata TO intelliquery_reader;

-- A separate place for the automated tests, so they never touch your own tables.
CREATE SCHEMA IF NOT EXISTS mydata_test AUTHORIZATION intelliquery_loader;
GRANT USAGE ON SCHEMA mydata_test TO intelliquery_reader;
