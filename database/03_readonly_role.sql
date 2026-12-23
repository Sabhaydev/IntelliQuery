-- The only role the web app ever uses. It can SELECT from three tables, nothing else.
-- The password is for the local sandbox; change it here and in backend/.env together.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'intelliquery_reader') THEN
        CREATE ROLE intelliquery_reader LOGIN PASSWORD 'reader_local_only';
    END IF;
END $$;

ALTER ROLE intelliquery_reader NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 20;
ALTER ROLE intelliquery_reader SET default_transaction_read_only = on;
ALTER ROLE intelliquery_reader SET statement_timeout = '3s';
ALTER ROLE intelliquery_reader SET work_mem = '4MB';
ALTER ROLE intelliquery_reader SET temp_file_limit = '32MB';

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE CREATE, TEMPORARY ON DATABASE intelliquery FROM PUBLIC;
GRANT CONNECT ON DATABASE intelliquery TO intelliquery_reader;
GRANT USAGE ON SCHEMA public TO intelliquery_reader;
GRANT SELECT ON departments, employees, job_roles TO intelliquery_reader;
