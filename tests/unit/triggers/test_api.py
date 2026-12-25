import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from polyidus.config import Config
from polyidus.store.sqlite import SqliteStore, StoreUnavailable
from polyidus.triggers.api import MAX_BODY_BYTES, create_app
from polyidus.triggers.schemas import DriftRunRequest
from polyidus.triggers.service import DriftRunService

FIXTURES = Path(__file__).parents[2] / "fixtures" / "evidently" / "0.7.23"
AUTH = {"Authorization": "Bearer churn-token"}
URL = "/v1/drift-runs"


def config(**submitter) -> Config:
    job = {"token": "env:CHURN_TOKEN", "systems": ["churn"], **submitter}
    return Config.model_validate(
        {"submitters": {"job": job}, "systems": {"churn": {}, "fraud": {}}}
    )


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("CHURN_TOKEN", "churn-token")


@pytest.fixture
def store(tmp_path) -> SqliteStore:
    return SqliteStore(tmp_path / "test.db")


@pytest.fixture
def client(store) -> TestClient:
    return TestClient(create_app(config(), DriftRunService(store, config())))


def nothing_saved(store: SqliteStore) -> bool:
    with store.transaction() as tx:
        return tx.newest_period_end("churn") is None and tx.newest_period_end("fraud") is None


def body(**overrides) -> dict:
    return {
        "schema_version": "1",
        "run_id": "r1",
        "system": "churn",
        "tool": "custom",
        "finished_at": "2027-01-12T07:34:00+05:30",
        "current": {"start": "2027-01-05T00:00:00Z", "end": "2027-01-12T00:00:00Z", "rows": 5},
        "reference": {"start": "2026-12-08T00:00:00Z", "end": "2027-01-05T00:00:00Z"},
        "result": {"features": [{"feature": "minutes_watched", "drifted": True}]},
        **overrides,
    }


def test_custom_run(client):
    r = client.post(URL, json=body(), headers=AUTH)
    assert r.status_code == 202
    assert r.json() == {
        "run_id": "r1",
        "revision": 1,
        "decision": "investigating",
        "features": [
            {
                "feature": "minutes_watched",
                "outcome": "drifted",
                "method": None,
                "score": None,
                "threshold": None,
                "incident_id": 1,
            }
        ],
    }


def test_exact_retry_returns_200_and_the_original_answer(client):
    first = client.post(URL, json=body(), headers=AUTH)
    retry = client.post(URL, json=dict(reversed(body().items())), headers=AUTH)
    assert (first.status_code, retry.status_code) == (202, 200)
    assert retry.json() == first.json()


def test_503_when_the_database_fails(client, store, monkeypatch):
    def fail():
        raise StoreUnavailable("disk details")

    monkeypatch.setattr(store, "transaction", fail)
    r = client.post(URL, json=body(), headers=AUTH)
    assert r.status_code == 503
    assert "disk details" not in r.text


def test_times_are_converted_to_utc():
    req = DriftRunRequest.model_validate(body())
    assert req.finished_at == datetime(2027, 1, 12, 2, 4, tzinfo=UTC)
    assert req.finished_at.tzinfo is UTC


def test_evidently_run(client):
    result = json.loads((FIXTURES / "distance.json").read_text(encoding="utf-8"))
    request = body(tool="evidently", tool_version="0.7.23", result=result)
    r = client.post(URL, json=request, headers=AUTH)
    assert r.status_code == 202
    outcomes = {f["feature"]: f["outcome"] for f in r.json()["features"]}
    assert outcomes == {"minutes_watched": "drifted", "sessions": "ok", "device": "ok"}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic churn-token"}],
)
def test_401(client, store, headers):
    # Also with an invalid body: a stranger learns nothing about the format.
    for request in (body(), {}):
        r = client.post(URL, json=request, headers=headers)
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
    assert nothing_saved(store)


def test_403_does_not_reveal_which_systems_exist(client, store):
    existing = client.post(URL, json=body(system="fraud"), headers=AUTH)
    unknown = client.post(URL, json=body(system="nope"), headers=AUTH)
    assert existing.status_code == unknown.status_code == 403
    assert existing.json() == unknown.json()
    assert nothing_saved(store)


@pytest.mark.parametrize("chunked", [False, True])
def test_413(client, store, chunked):
    data = b"x" * (MAX_BODY_BYTES + 1)
    content = iter([data[:1000], data[1000:]]) if chunked else data
    assert client.post(URL, content=content, headers=AUTH).status_code == 413
    assert nothing_saved(store)


@pytest.mark.parametrize(
    ("overrides", "path"),
    [
        ({"tool": "nannyml"}, "tool"),
        ({"schema_version": "2"}, "schema_version"),
        ({"run_id": ""}, "run_id"),
        ({"finished_at": "2027-01-12T02:04:00"}, "finished_at"),  # no offset
        ({"current": {"start": "2027-01-05T00:00:00Z"}}, "current.end"),
        (
            {"current": {"start": "2027-01-05T00:00:00Z", "end": "2027-01-05T00:00:00Z"}},
            "current",
        ),
        ({"report_url": "not a url"}, "report_url"),
        ({"systm": "churn"}, "systm"),
        ({"result": []}, "result"),
        ({"result": {"features": []}}, "result.features"),
        ({"tool": "evidently", "result": {}}, "tool_version"),
    ],
)
def test_422_names_the_field(client, store, overrides, path):
    r = client.post(URL, json=body(**overrides), headers=AUTH)
    assert r.status_code == 422
    assert [e["path"] for e in r.json()["errors"]] == [path]
    assert nothing_saved(store)


def test_422_for_malformed_json(client):
    r = client.post(URL, content=b"{", headers={**AUTH, "Content-Type": "application/json"})
    assert r.status_code == 422


def test_errors_do_not_echo_values(client):
    r = client.post(URL, json=body(tool="private-value"), headers=AUTH)
    assert "private-value" not in r.text


def test_config_rejects_a_literal_secret_without_repeating_it():
    with pytest.raises(ValueError) as e:
        config(token="s3cret-value")
    assert "s3cret-value" not in str(e.value)


def test_config_rejects_an_unset_secret(monkeypatch):
    monkeypatch.delenv("CHURN_TOKEN")
    with pytest.raises(ValueError, match="missing or empty"):
        config()


def test_config_rejects_an_unknown_system():
    with pytest.raises(ValueError, match="unknown systems"):
        config(systems=["chrun"])
