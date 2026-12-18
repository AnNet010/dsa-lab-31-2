from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import engine
from app.main import PATH, app
from scripts.create_schema import main as create_schema_main

client = TestClient(app)


def headers(role: str = "initiator") -> dict[str, str]:
    return {"X-Role": role, "X-Actor": "Test user"}


@pytest.fixture(scope="session", autouse=True)
def schema():
    create_schema_main()


def create(amount: float = 100) -> str:
    response = client.post(
        PATH,
        headers=headers(),
        json={
            "title": "Monitor",
            "department": "IT",
            "supplier": "Vendor",
            "quantity": 2,
            "amount": amount,
            "justification": "Workplace",
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def action(item: str, name: str, role: str, **data):
    return client.post(f"{PATH}/{item}/actions/{name}", headers=headers(role), json=data)


def to_checks() -> str:
    item = create()
    assert action(item, "submit", "initiator").status_code == 200
    assert action(item, "approve", "manager").status_code == 200
    return item


def test_create_and_history():
    item = create()
    assert client.get(f"{PATH}/{item}").json()["status"] == "draft"
    history = client.get(f"{PATH}/{item}/history").json()
    assert history[0]["from_status"] is None
    assert history[0]["action"] == "create"


def test_revision_and_submit():
    item = create()
    assert action(item, "submit", "initiator").json()["status"] == "on_review"
    assert action(item, "return_changes", "manager", comment="Fix amount").json()["status"] == "revision"
    result = action(item, "submit", "initiator", amount=250)
    assert result.json()["status"] == "on_review"
    assert float(result.json()["amount"]) == 250


def test_invalid_state_and_role():
    item = create()
    assert action(item, "approve", "manager").status_code == 409
    response = action(item, "submit", "manager")
    assert response.status_code == 403
    assert set(response.json()) == {"error", "detail"}


def test_invalid_amount_and_validation():
    item = create(0)
    assert action(item, "submit", "initiator").status_code == 422
    assert len(client.get(f"{PATH}/{item}/history").json()) == 1
    assert client.post(PATH, headers=headers(), json={}).status_code == 422
    assert client.get(f"{PATH}/{uuid4()}").status_code == 404


@pytest.mark.parametrize("budget,supplier,expected", [
    (True, True, "ready"),
    (False, True, "rejected"),
    (True, False, "rejected"),
    (False, False, "rejected"),
])
def test_parallel_checks(budget: bool, supplier: bool, expected: str):
    item = to_checks()
    assert action(item, "check_supplier", "procurement", supplier_ok=supplier).json()["status"] == "checks"
    assert action(item, "finalize", "system").status_code == 422
    assert action(item, "check_budget", "finance", budget_ok=budget).json()["status"] == "checks"
    assert action(item, "check_budget", "finance", budget_ok=True).status_code == 409
    assert action(item, "finalize", "system").json()["status"] == expected
    if expected == "ready":
        assert action(item, "complete", "procurement").json()["status"] == "completed"
    assert client.get(f"{PATH}/{item}/actions", headers=headers("procurement")).json() == {"actions": []}


def test_health():
    assert client.get("/health").json() == {"status": "ok", "db": "ok"}
    assert False, "Специальное падение теста для проверки раздела XI"


def test_history_immutable():
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL trigger required")
    from sqlalchemy.exc import DBAPIError

    create()
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE purchase_history SET comment = 'changed'"))