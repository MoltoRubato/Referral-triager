"""
Tests for the referral triage service.

Run with:
    pytest -q
"""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import ReferralIn, Specialty, Urgency
from app.triage import _rule_based_triage


# --------------------------------------------------------------------------- #
# Pure triage unit tests                                                      #
# --------------------------------------------------------------------------- #

def _ref(**overrides) -> ReferralIn:
    base = dict(
        patient_id="pat_001",
        referring_provider_npi="1234567890",
        specialty=Specialty.CARDIOLOGY,
        reason="follow up",
        icd10_codes=[],
    )
    base.update(overrides)
    return ReferralIn(**base)


def test_stat_icd10_escalates() -> None:
    result = _rule_based_triage(_ref(icd10_codes=["I21.4"]))
    assert result.urgency == Urgency.STAT
    assert result.confidence >= 0.9


def test_oncology_icd10_escalates() -> None:
    # Any C-prefixed neoplasm should be STAT
    result = _rule_based_triage(_ref(icd10_codes=["C50.911"]))
    assert result.urgency == Urgency.STAT


def test_urgent_keyword_in_reason() -> None:
    result = _rule_based_triage(_ref(reason="Patient reports chest pain on exertion."))
    assert result.urgency == Urgency.URGENT


def test_routine_when_nothing_urgent() -> None:
    result = _rule_based_triage(_ref(reason="Annual cardiology follow-up."))
    assert result.urgency == Urgency.ROUTINE


def test_requested_urgency_respected_when_no_signals() -> None:
    result = _rule_based_triage(
        _ref(reason="Routine review.", requested_urgency=Urgency.URGENT)
    )
    assert result.urgency == Urgency.URGENT


# --------------------------------------------------------------------------- #
# HTTP layer integration tests                                                #
# --------------------------------------------------------------------------- #

@pytest.fixture()
def client() -> TestClient:
    # TestClient triggers the lifespan, which wires up the in-memory fakes.
    with TestClient(app) as c:
        yield c


def test_healthz(client: TestClient) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_create_and_fetch_referral(client: TestClient) -> None:
    payload = {
        "patient_id": "pat_007",
        "referring_provider_npi": "1234567890",
        "specialty": "cardiology",
        "reason": "Patient reports chest pain on exertion.",
        "icd10_codes": ["R07.9"],
    }
    create_resp = client.post("/referrals", json=payload)
    assert create_resp.status_code == 201
    body = create_resp.json()
    assert body["patient_id"] == "pat_007"
    assert body["triage"]["urgency"] == "urgent"
    referral_id = body["referral_id"]

    fetch_resp = client.get(f"/referrals/{referral_id}")
    assert fetch_resp.status_code == 200
    assert fetch_resp.json()["referral_id"] == referral_id


def test_fetch_missing_referral_returns_404(client: TestClient) -> None:
    resp = client.get("/referrals/ref_does_not_exist")
    assert resp.status_code == 404


def test_list_referrals_by_patient(client: TestClient) -> None:
    for reason in ["First visit", "chest pain follow-up"]:
        client.post(
            "/referrals",
            json={
                "patient_id": "pat_list",
                "referring_provider_npi": "1234567890",
                "specialty": "cardiology",
                "reason": reason,
            },
        )

    resp = client.get("/referrals", params={"patient_id": "pat_list"})
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_list_referrals_requires_patient_id(client: TestClient) -> None:
    resp = client.get("/referrals")
    assert resp.status_code == 400
