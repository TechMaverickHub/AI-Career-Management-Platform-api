import json
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.errors import ProviderError
from app.models.agent import AgentRun
from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.profile_optimizer import ProfileRecommendation
from app.services import llm_service
from tests.fakes import FakeProvider

CHAT = "/api/v1/assistant/chat"
MEMORY = "/api/v1/assistant/memory"
RUNS = "/api/v1/assistant/runs"
RECOMMENDATIONS = "/api/v1/profile-optimizer/recommendations"
MESSAGE = "I can't relocate before March, and my goal is an AI engineering role."
ANSWER = json.dumps({"answer": "Noted. Focus on remote AI roles.", "sources": []})
CONSTRAINT = {
    "kind": "constraint",
    "content": "Cannot relocate before March",
    "quote": "I can't relocate before March",
}
GOAL = {
    "kind": "goal",
    "content": "Wants an AI engineering role",
    "quote": "my goal is an AI engineering role",
}


def _proposals(*memories: dict[str, str]) -> str:
    return json.dumps({"memories": list(memories)})


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


@pytest.fixture
def ollama(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["ollama"]


def _chat(client: TestClient, headers: dict[str, str], message: str = MESSAGE) -> dict[str, Any]:
    response = client.post(CHAT, headers=headers, json={"message": message})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _memories(client: TestClient, headers: dict[str, str], **params: str) -> list[dict[str, Any]]:
    return client.get(MEMORY, headers=headers, params=params).json()["data"]


def _run(client: TestClient, headers: dict[str, str], run_id: str) -> dict[str, Any]:
    return client.get(f"{RUNS}/{run_id}", headers=headers).json()["data"]


def _decide(client: TestClient, headers: dict[str, str], rec_id: str, action: str) -> Any:
    return client.post(f"{RECOMMENDATIONS}/{rec_id}/{action}", headers=headers)


def _active_memory(
    client: TestClient, headers: dict[str, str], groq: FakeProvider
) -> dict[str, Any]:
    groq.script = [ANSWER, _proposals(CONSTRAINT)]
    chat = _chat(client, headers)
    assert _decide(client, headers, chat["pending_approvals"][0], "approve").status_code == 200
    return _memories(client, headers)[0]


@pytest.mark.parametrize(("method", "path"), [("get", MEMORY), ("patch", f"{MEMORY}/x")])
def test_memory_needs_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_a_stated_fact_pauses_the_run_for_approval(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT, GOAL)]

    chat = _chat(client, auth_headers)

    assert len(chat["pending_approvals"]) == 2
    assert chat["message"]["content"] == "Noted. Focus on remote AI roles."  # answered anyway
    run = _run(client, auth_headers, chat["run_id"])
    assert run["status"] == "awaiting_approval"
    assert [log["event_type"] for log in run["audit_logs"]][-3:] == [
        "node.extract_memory",
        "node.request_approval",
        "run.paused",
    ]
    memories = {m["kind"]: m for m in _memories(client, auth_headers)}
    assert memories["constraint"]["status"] == "pending"
    assert memories["constraint"]["source_run_id"] == chat["run_id"]
    assert memories["constraint"]["pending_recommendation_id"] in chat["pending_approvals"]
    draft = client.get(
        f"{RECOMMENDATIONS}/{memories['constraint']['pending_recommendation_id']}",
        headers=auth_headers,
    ).json()["data"]
    assert (draft["section"], draft["suggested_content"]) == (
        "career_memory",
        "constraint: Cannot relocate before March",
    )
    assert draft["supporting_evidence"][0]["quote"] == "I can't relocate before March"


def test_decisions_resume_the_run_and_approved_memories_become_context(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT, GOAL)]
    chat = _chat(client, auth_headers)
    first, second = chat["pending_approvals"]

    assert _decide(client, auth_headers, first, "approve").status_code == 200
    assert _run(client, auth_headers, chat["run_id"])["status"] == "awaiting_approval"
    assert _decide(client, auth_headers, second, "reject").status_code == 200

    paused = _run(client, auth_headers, chat["run_id"])
    assert paused["status"] == "completed"
    assert paused["audit_logs"][-1]["event_type"] == "approvals.resolved"
    statuses = sorted(m["status"] for m in _memories(client, auth_headers))
    assert statuses == ["active", "rejected"]

    groq.script = [ANSWER, _proposals()]
    _chat(client, auth_headers, "What should I focus on next?")  # "I": extraction runs
    context_request = groq.requests[2]  # the third call: the new chat's answer
    assert '"memory": [{"kind": "constraint", "content": "Cannot relocate before March"}]' in (
        context_request.user
    )
    assert "AI engineering role" not in context_request.user  # rejected: never context


def test_each_decision_is_a_linked_run(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT)]
    chat = _chat(client, auth_headers)

    _decide(client, auth_headers, chat["pending_approvals"][0], "approve")

    resumed = db_session.scalars(
        select(AgentRun).where(AgentRun.resumed_from_run_id == chat["run_id"])
    ).one()
    run = _run(client, auth_headers, resumed.id)
    assert (run["workflow_name"], run["status"]) == ("memory_decision", "completed")
    applied = run["audit_logs"][0]
    assert applied["event_type"] == "decision.applied"
    assert applied["metadata"] == {"decision": "approved", "kind": "constraint"}


def test_no_first_person_statement_no_extraction(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ANSWER]

    chat = _chat(client, auth_headers, "Which jobs are open?")

    assert len(groq.requests) == 1  # only the answer
    assert chat["pending_approvals"] == []
    assert _run(client, auth_headers, chat["run_id"])["status"] == "completed"


def test_an_unquoted_fact_is_rejected_and_the_chat_still_answers(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, ollama: FakeProvider
) -> None:
    invented = _proposals(
        {"kind": "goal", "content": "Wants to be a CTO", "quote": "I want to be a CTO"}
    )
    groq.script = [ANSWER, invented, invented]
    ollama.script = [invented, invented]

    chat = _chat(client, auth_headers)

    assert chat["message"]["content"] == "Noted. Focus on remote AI roles."
    assert chat["pending_approvals"] == []
    run = _run(client, auth_headers, chat["run_id"])
    assert run["status"] == "completed"
    extraction = next(
        log for log in run["audit_logs"] if log["event_type"] == "node.extract_memory"
    )
    assert extraction["validation_result"] == {"valid": False, "error_code": "PROVIDER_UNAVAILABLE"}
    assert _memories(client, auth_headers) == []


def test_quota_during_extraction_keeps_the_answer(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ANSWER, ProviderError("quota", "limit")]

    chat = _chat(client, auth_headers)

    assert chat["pending_approvals"] == []
    run = _run(client, auth_headers, chat["run_id"])
    extraction = next(
        log for log in run["audit_logs"] if log["event_type"] == "node.extract_memory"
    )
    assert extraction["validation_result"]["error_code"] == "PROVIDER_QUOTA_EXCEEDED"


def test_known_facts_are_not_proposed_again(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT)]
    _chat(client, auth_headers)
    groq.script = [ANSWER, _proposals({**CONSTRAINT, "content": "cannot relocate  before march"})]

    again = _chat(client, auth_headers)

    assert again["pending_approvals"] == []
    assert len(_memories(client, auth_headers)) == 1


def test_archiving_applies_but_content_changes_need_approval(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    memory = _active_memory(client, auth_headers, groq)
    url = f"{MEMORY}/{memory['id']}"

    archived = client.patch(url, headers=auth_headers, json={"status": "archived"})
    blocked = client.patch(
        url, headers=auth_headers, json={"content": "Can relocate from April", "status": "active"}
    )

    assert archived.json()["data"]["status"] == "archived"
    assert blocked.status_code == 409
    error = blocked.json()["error"]
    assert error["code"] == "APPROVAL_REQUIRED"
    assert error["details"][0]["field"] == "body.content"
    rec_id = error["details"][1]["message"]
    unchanged = _memories(client, auth_headers)[0]
    assert (unchanged["status"], unchanged["content"]) == (
        "archived",
        "Cannot relocate before March",
    )
    assert unchanged["pending_recommendation_id"] == rec_id

    assert _decide(client, auth_headers, rec_id, "approve").status_code == 200
    updated = _memories(client, auth_headers)[0]
    assert (updated["content"], updated["version"], updated["status"]) == (
        "Can relocate from April",
        2,
        "archived",
    )
    events = db_session.scalars(select(AuditEvent)).all()
    assert {"memory.change_blocked", "memory.change_approved", "memory.updated"} <= {
        e.event_type for e in events
    }
    text = " ".join(f"{e.summary} {e.event_metadata}" for e in events)
    assert "relocate" not in text  # the audit never holds memory text


def test_patch_rules(client: TestClient, auth_headers: dict[str, str], groq: FakeProvider) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT)]
    chat = _chat(client, auth_headers)
    pending = _memories(client, auth_headers)[0]

    not_yet = client.patch(
        f"{MEMORY}/{pending['id']}", headers=auth_headers, json={"status": "archived"}
    )
    edit = client.post(
        f"{RECOMMENDATIONS}/{chat['pending_approvals'][0]}/edit",
        headers=auth_headers,
        json={"suggested_content": "x"},
    )

    assert not_yet.status_code == 409
    assert not_yet.json()["error"]["details"][0]["message"] == "pending"
    assert edit.status_code == 409  # structured change: reject and restate instead
    assert client.patch(f"{MEMORY}/missing", headers=auth_headers, json={}).status_code == 404
    bad = client.patch(f"{MEMORY}/{pending['id']}", headers=auth_headers, json={"kind": "mood"})
    assert bad.status_code == 422


def test_an_expired_proposal_expires_its_memory(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT)]
    chat = _chat(client, auth_headers)
    recommendation = db_session.get(ProfileRecommendation, chat["pending_approvals"][0])
    assert recommendation is not None
    recommendation.expires_at = utc_now() - timedelta(minutes=1)
    db_session.commit()

    memory = _memories(client, auth_headers)[0]

    assert memory["status"] == "expired"
    assert memory["pending_recommendation_id"] is None


def test_list_filters(client: TestClient, auth_headers: dict[str, str], groq: FakeProvider) -> None:
    groq.script = [ANSWER, _proposals(CONSTRAINT, GOAL)]
    _chat(client, auth_headers)

    goals = _memories(client, auth_headers, kind="goal")
    pending = client.get(MEMORY, headers=auth_headers, params={"status": "pending"}).json()

    assert [m["kind"] for m in goals] == ["goal"]
    assert pending["meta"]["total"] == 2
    assert client.get(MEMORY, headers=auth_headers, params={"kind": "mood"}).status_code == 422
