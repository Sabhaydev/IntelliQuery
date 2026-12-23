"""Tests run against the real sample database. Start it first with: npm run db"""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schema_meta import get_schema


@pytest.fixture(scope="session")
def schema():
    return get_schema()


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


@pytest.fixture(scope="session")
def post(client):
    def call(path, status=200, **body):
        r = client.post(f"/api/sql/{path}", json=body)
        assert r.status_code == status, r.text
        return r.json()
    return call


@pytest.fixture(scope="session")
def rows(post):
    def call(sql):
        r = post("execute", query=sql)
        assert r["success"], r["errors"]
        return r["rows"]
    return call
