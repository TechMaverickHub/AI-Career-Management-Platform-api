import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.core.logging import REDACTED, JsonFormatter


def _format(**extra: object) -> dict:
    record = logging.makeLogRecord({"name": "test", "levelname": "INFO", "msg": "event", **extra})
    return json.loads(JsonFormatter().format(record))


def test_formatter_writes_json_with_extra_fields() -> None:
    line = _format(path="/api/v1/health", status=200)

    assert line["message"] == "event"
    assert line["path"] == "/api/v1/health"
    assert line["status"] == 200


def test_formatter_redacts_sensitive_keys_at_any_depth() -> None:
    line = _format(password="hunter2", payload={"Authorization": "Bearer abc", "ok": 1})

    assert line["password"] == REDACTED
    assert line["payload"] == {"Authorization": REDACTED, "ok": 1}


def test_each_request_is_logged_once_with_the_id_it_returns(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        response = client.get("/api/v1/health")

    records = [r for r in caplog.records if r.name == "app.request"]
    assert len(records) == 1
    line = json.loads(JsonFormatter().format(records[0]))
    assert line["request_id"] == response.headers["x-request-id"]
    assert line["method"] == "GET"
    assert line["status"] == 200
