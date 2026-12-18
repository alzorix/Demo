import csv
import json
import os
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

from panel import database, settings
from panel.database import Event, Session, now
from panel.main import app
from panel.password import hash_password
from panel.reports import statistics

RULES = (settings.ROOT / "example.json").read_text(encoding="utf-8")
PASSWORD_HASH = hash_password("test-only")


@pytest.fixture
def client(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
        schema = "test_" + uuid4().hex
        with engine.begin() as conn:
            conn.execute(CreateSchema(schema))
        engine = engine.execution_options(schema_translate_map={None: schema})
    else:
        engine = create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setitem(Session.kw, "bind", engine)
    monkeypatch.setattr(settings, "LOGIN", "tester")
    monkeypatch.setattr(settings, "PASSWORD_HASH", PASSWORD_HASH)
    monkeypatch.setattr(settings, "MODSERVICE_URL", "http://moderator")
    try:
        with TestClient(app, base_url="https://testserver") as client:
            yield client
    finally:
        if url:
            with engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def login(client):
    response = client.post("/login", data={"username": "tester", "password": "test-only"})
    assert response.status_code == 200
    return response.context["request"].session["csrf"]


def test_history_requires_login(client):
    assert client.get("/history").url.path == "/login"

    response = client.post("/login", data={"username": "tester", "password": "wrong"})
    assert response.status_code == 401
    assert client.get("/history").url.path == "/login"

    login(client)
    history = client.get("/history")
    assert history.status_code == 200
    assert history.url.path == "/history"


def test_violation_appears_in_history(client):
    reply = httpx.Response(200, json={"verdict": "violation", "layer_level": "L1"})
    with patch("httpx.post", return_value=reply):
        response = client.post(
            "/moderate", json={"content": "Купите у нас", "ruleset": json.loads(RULES)}
        )

    assert response.status_code == 200
    assert response.json() == reply.json()

    login(client)
    history = client.get("/history?verdict=violation")
    assert "Купите у нас" in history.text
    assert "L1" in history.text


def test_admin_crud_and_csrf(client):
    csrf = login(client)
    assert client.post("/rules", data={"source": RULES}).status_code == 403
    assert client.post("/rules", data={"csrf": csrf, "source": RULES}).status_code == 200
    changed = json.dumps({**json.loads(RULES), "name": "Edited"})
    client.post("/rules", data={"csrf": csrf, "source": changed, "rule_id": 1})
    assert "Edited" in client.get("/rules/1").text
    assert "Edited" in client.get("/rules").text
    assert client.post("/rules/1/delete", data={"csrf": csrf}).status_code == 200
    assert client.get("/rules/1").status_code == 404


def test_csv_has_one_result_per_nonempty_line(client):
    csrf = login(client)
    saved = client.post("/rules", data={"csrf": csrf, "source": RULES})
    assert saved.status_code == 200

    files = {"upload": ("messages.txt", "Привет\n\nПока".encode())}
    reply = httpx.Response(200, json={"verdict": "allowed"})
    with patch("httpx.post", return_value=reply):
        upload = client.post("/files", data={"csrf": csrf, "rule_id": 1}, files=files)
    assert upload.status_code == 200

    download = client.get("/files/1.csv")
    assert download.status_code == 200
    rows = list(csv.DictReader(download.text.splitlines(), delimiter=";"))
    assert len(rows) == 2
    assert rows[0]["content"] == "Привет"
    assert rows[1]["content"] == "Пока"


def test_weekly_statistics_exclude_old_checks(client):
    today = Event(content="Сегодня", request_body=b"{}", verdict="allowed")
    old_violation = Event(content="Давно", request_body=b"{}", verdict="violation")
    old_violation.created_at = now() - timedelta(days=8)

    with Session.begin() as db:
        db.add(today)
        db.add(old_violation)

    with Session() as db:
        week = statistics(db, 7)
        two_weeks = statistics(db, 14)

    assert week["total"] == 1
    assert week["counts"]["violation"] == 0
    assert two_weeks["total"] == 2
    assert two_weeks["counts"]["violation"] == 1