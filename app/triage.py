"""
Triage logic.

In production this would call Vertex AI (Gemini) with a structured prompt to
classify urgency. For local dev and testing we use a deterministic rule-based
classifier and only call Vertex AI when explicitly enabled.

The point is to keep the *interface* identical so swapping the implementation
is a one-line change. This is a useful pattern for healthcare code — you want
deterministic behaviour in tests, and stochastic behaviour only in real
inference.
"""

import logging
import os
from typing import Optional

from .models import ReferralIn, TriageResult, Urgency

logger = logging.getLogger(__name__)

# ICD-10 prefixes that indicate likely urgent or STAT referrals.
# Real triage would use a much richer ontology, but this is illustrative.
_STAT_ICD10_PREFIXES = {
    "I21",  # Acute MI
    "I63",  # Cerebral infarction
    "I26",  # Pulmonary embolism
    "C",    # Any neoplasm — escalate by default, oncology workflow
}

_URGENT_KEYWORDS = {
    "chest pain",
    "shortness of breath",
    "syncope",
    "rapid weight loss",
    "hemoptysis",
    "rectal bleeding",
}


def _rule_based_triage(referral: ReferralIn) -> TriageResult:
    """Deterministic triage — used for tests and as a safety net."""
    reason_lower = referral.reason.lower()

    # STAT signals
    for code in referral.icd10_codes:
        for prefix in _STAT_ICD10_PREFIXES:
            if code.upper().startswith(prefix):
                return TriageResult(
                    urgency=Urgency.STAT,
                    confidence=0.95,
                    reasoning=f"ICD-10 {code} matched STAT prefix {prefix}.",
                    suggested_workup=["12-lead ECG", "Troponin", "CBC"],
                )

    # URGENT signals
    for kw in _URGENT_KEYWORDS:
        if kw in reason_lower:
            return TriageResult(
                urgency=Urgency.URGENT,
                confidence=0.8,
                reasoning=f"Reason contains urgent keyword: '{kw}'.",
                suggested_workup=["CBC", "BMP", "Specialty-specific imaging"],
            )

    # Honour clinician-requested urgency if provided
    if referral.requested_urgency:
        return TriageResult(
            urgency=referral.requested_urgency,
            confidence=0.7,
            reasoning="Defaulting to clinician-requested urgency.",
            suggested_workup=[],
        )

    return TriageResult(
        urgency=Urgency.ROUTINE,
        confidence=0.6,
        reasoning="No urgent indicators detected.",
        suggested_workup=[],
    )


async def _vertex_ai_triage(referral: ReferralIn) -> Optional[TriageResult]:
    """
    Stub for the Vertex AI / Gemini call. In production this would build a
    structured prompt, call the model, and parse a JSON response into a
    TriageResult. We deliberately keep this as a stub so the project runs
    without GCP credentials in CI.
    """
    # Wire-up would look roughly like:
    #
    # from google import genai
    # client = genai.Client(vertexai=True, project=PROJECT, location=LOCATION)
    # resp = await client.aio.models.generate_content(
    #     model="gemini-2.5-flash",
    #     contents=build_prompt(referral),
    #     config={"response_mime_type": "application/json"},
    # )
    # return TriageResult.model_validate_json(resp.text)
    logger.info("Vertex AI triage stub called — falling back to rule-based.")
    return None


async def triage(referral: ReferralIn) -> TriageResult:
    """Main entry point — try Vertex AI first if enabled, else rules."""
    if os.environ.get("USE_VERTEX_AI", "false").lower() == "true":
        result = await _vertex_ai_triage(referral)
        if result is not None:
            return result

    return _rule_based_triage(referral)
