-- IntelliQuery sample schema (PDF section 9).
-- Note: employees has NO department name column. Names live in departments.
DROP TABLE IF EXISTS job_roles, employees, departments CASCADE;

CREATE TABLE departments (
    department_id   integer PRIMARY KEY,
    department_name text NOT NULL UNIQUE
);

CREATE TABLE employees (
    employee_id   integer PRIMARY KEY,
    employee_name text NOT NULL,
    department_id integer REFERENCES departments (department_id),
    salary        integer NOT NULL CHECK (salary >= 0)
);

CREATE TABLE job_roles (
    role_id     integer PRIMARY KEY,
    employee_id integer NOT NULL REFERENCES employees (employee_id),
    role_name   text NOT NULL
);
