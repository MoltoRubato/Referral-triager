"""
Pydantic models for incoming referrals.

We model a *subset* of the FHIR R4 ServiceRequest resource — just enough to
demonstrate the triage flow without dragging in the full spec. In production
you would use a library like fhir.resources to validate against full FHIR
schemas, but this is a deliberately minimal shape.
"""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Urgency(str, Enum):
    ROUTINE = "routine"
    URGENT = "urgent"
    STAT = "stat"  # immediate, life-threatening


class Specialty(str, Enum):
    CARDIOLOGY = "cardiology"
    ONCOLOGY = "oncology"
    NEUROLOGY = "neurology"
    ORTHOPEDICS = "orthopedics"
    GASTROENTEROLOGY = "gastroenterology"
    OTHER = "other"


class ReferralIn(BaseModel):
    """Incoming referral payload — loosely modelled on FHIR ServiceRequest."""

    patient_id: str = Field(..., description="EHR patient identifier")
    referring_provider_npi: str = Field(..., description="Referring clinician's NPI")
    specialty: Specialty
    reason: str = Field(..., min_length=3, max_length=2000)
    icd10_codes: list[str] = Field(default_factory=list)
    requested_urgency: Optional[Urgency] = None
    received_at: datetime = Field(default_factory=_utcnow)


class TriageResult(BaseModel):
    """Output of the triage step."""

    urgency: Urgency
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str
    suggested_workup: list[str] = Field(default_factory=list)


class ReferralStored(BaseModel):
    """What we persist + return to the caller."""

    referral_id: str
    patient_id: str
    specialty: Specialty
    triage: TriageResult
    status: str = "queued"
    created_at: datetime
