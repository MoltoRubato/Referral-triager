"""
FastAPI entry point for the referral triage service.

Endpoints
---------
GET  /healthz           — liveness probe for Cloud Run.
POST /referrals         — accept a referral, triage it, persist, emit event.
GET  /referrals/{id}    — fetch a stored referral.
GET  /referrals?patient_id=... — list referrals for a patient.

Run locally with:
    uvicorn app.main:app --reload
"""

import logging
import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, Query

from .models import ReferralIn, ReferralStored
from .storage import (
    REFERRAL_EVENTS_TOPIC,
    REFERRALS_COLLECTION,
    get_firestore,
    get_pubsub,
    new_referral_id,
    utcnow,
)
from .triage import triage

# stdout logging is what Cloud Run expects — it ships these to Cloud Logging.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.db = get_firestore()
    app.state.pubsub = get_pubsub()
    logger.info("Started referral-triage service.")
    yield
    logger.info("Shutting down.")


app = FastAPI(
    title="Referral Triage Service",
    description="Ingest, triage, and persist specialty referrals.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@app.post("/referrals", response_model=ReferralStored, status_code=201)
async def create_referral(referral: ReferralIn) -> ReferralStored:
    """Accept a referral, triage it, persist, emit event."""
    triage_result = await triage(referral)
    referral_id = new_referral_id()
    created_at = utcnow()

    stored = ReferralStored(
        referral_id=referral_id,
        patient_id=referral.patient_id,
        specialty=referral.specialty,
        triage=triage_result,
        status="queued",
        created_at=created_at,
    )

    # Persist. We store the original referral alongside the triage output so
    # we have an audit trail of what was decided and why.
    doc = {
        **stored.model_dump(mode="json"),
        "raw_referral": referral.model_dump(mode="json"),
    }
    await app.state.db.write(REFERRALS_COLLECTION, referral_id, doc)

    # Emit an event so downstream consumers (notifications, coordinator
    # dashboards, etc.) can react asynchronously. STAT cases get a higher
    # priority attribute so subscribers can filter.
    await app.state.pubsub.publish(
        REFERRAL_EVENTS_TOPIC,
        {
            "event": "referral.created",
            "referral_id": referral_id,
            "patient_id": referral.patient_id,
            "urgency": triage_result.urgency.value,
        },
    )

    logger.info(
        "Created referral %s for patient %s (urgency=%s).",
        referral_id,
        referral.patient_id,
        triage_result.urgency,
    )
    return stored


@app.get("/referrals/{referral_id}", response_model=ReferralStored)
async def get_referral(referral_id: str) -> ReferralStored:
    doc = await app.state.db.read(REFERRALS_COLLECTION, referral_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="referral not found")
    # The stored doc has extra fields (raw_referral); we strip those.
    return ReferralStored.model_validate(doc)


@app.get("/referrals", response_model=list[ReferralStored])
async def list_referrals(
    patient_id: Optional[str] = Query(None),
) -> list[ReferralStored]:
    if not patient_id:
        raise HTTPException(
            status_code=400,
            detail="patient_id query parameter is required",
        )
    docs = await app.state.db.query_by_field(
        REFERRALS_COLLECTION, "patient_id", patient_id
    )
    return [ReferralStored.model_validate(d) for d in docs]
