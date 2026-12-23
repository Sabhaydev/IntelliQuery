-- Rows 101-104 are exactly the rows in the PDF.
-- The extra rows make NULLs, unmatched joins, duplicates and grouping visible,
-- without changing any expected output in the PDF's scenarios:
--   IT = Rahul, Amit; salary > 40000 = Amit, Rahul; only IT averages above 40000.
INSERT INTO departments (department_id, department_name) VALUES
    (1, 'IT'),
    (2, 'HR'),
    (3, 'Finance'),
    (4, 'Marketing');           -- nobody works here yet (shows LEFT/RIGHT JOIN)

INSERT INTO employees (employee_id, employee_name, department_id, salary) VALUES
    (101, 'Rahul',  1,    45000),
    (102, 'Priya',  2,    35000),
    (103, 'Amit',   1,    55000),
    (104, 'Neha',   3,    40000),
    (105, 'Vikram', NULL, 30000), -- no department (shows IS NULL)
    (106, 'Sara',   2,    38000),
    (107, 'Karan',  3,    35000);

INSERT INTO job_roles (role_id, employee_id, role_name) VALUES
    (1, 101, 'Developer'),
    (2, 102, 'HR Executive'),
    (3, 103, 'Senior Developer'),
    (4, 104, 'Analyst'),
    (5, 106, 'HR Executive'),
    (6, 107, 'Analyst');         -- Vikram (105) has no role
