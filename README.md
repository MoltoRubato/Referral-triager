# referral-triage

A small async FastAPI service that ingests specialty-care referrals, triages
them by urgency, persists them to Firestore, and emits an event to Pub/Sub
for downstream consumers (patient notifications, coordinator dashboards,
etc.). Deployed to Cloud Run via GitHub Actions.

This is a tightly-scoped slice of the kind of pipeline you'd see at a
healthcare-coordination startup. It's small enough to read in one sitting,
but the architecture mirrors what production looks like.

## Architecture

```
   EHR (Epic / Cerner / athena)
              │  FHIR ServiceRequest
              ▼
   ┌──────────────────────┐
   │  FastAPI on Cloud Run│  ──► Firestore (referrals collection)
   │  /referrals          │
   └──────────────────────┘  ──► Pub/Sub (referral-events topic)
                                       │
                                       ├──► Cloud Function: SMS the patient
                                       └──► Coordinator dashboard
```

## Why these GCP services

- **Cloud Run** for the API. Serverless containers, scales to zero, ideal for
  pre-seed cost profiles. Single-region deployment, configurable concurrency,
  and Cloud Run injects `PORT` at runtime.
- **Firestore (Native mode)** for the source of truth. Document-shaped data
  fits how referrals naturally model (nested triage object + raw payload for
  audit), the async client pairs well with FastAPI, and indexes on
  `patient_id` make the most common query fast.
- **Pub/Sub** for fan-out. Anything that should react to a new referral
  (notify the patient, alert the coordinator on STAT cases, push to BigQuery
  for analytics) subscribes to the topic instead of coupling to the API.
- **Artifact Registry** for the container image.
- **Workload Identity Federation** so GitHub Actions can deploy without a
  long-lived service-account key — that key was a real foot-gun and WIF
  fixed it.
- **Cloud Logging** picks up stdout automatically; `PYTHONUNBUFFERED=1` in
  the Dockerfile means logs flush in real time, including from a crashing
  process.

## Running locally

```bash
pip install -r requirements.txt
pytest -q                              # runs against in-memory fakes
uvicorn app.main:app --reload          # http://127.0.0.1:8000/docs
```

`LOCAL_MODE=true` (the default) wires up in-memory Firestore and Pub/Sub
fakes so the service runs and tests pass with zero GCP credentials. Set
`LOCAL_MODE=false` in Cloud Run to talk to the real services.

## Example request

```bash
curl -s http://127.0.0.1:8000/referrals \
  -H 'content-type: application/json' \
  -d '{
    "patient_id": "pat_007",
    "referring_provider_npi": "1234567890",
    "specialty": "cardiology",
    "reason": "Patient reports chest pain on exertion.",
    "icd10_codes": ["R07.9"]
  }' | jq
```

Response:

```json
{
  "referral_id": "ref_a1b2c3d4e5f6",
  "patient_id": "pat_007",
  "specialty": "cardiology",
  "triage": {
    "urgency": "urgent",
    "confidence": 0.8,
    "reasoning": "Reason contains urgent keyword: 'chest pain'.",
    "suggested_workup": ["CBC", "BMP", "Specialty-specific imaging"]
  },
  "status": "queued",
  "created_at": "2026-05-15T02:00:00+00:00"
}
```

## What I'd do next

- Swap the rule-based triage for a real Vertex AI / Gemini call with
  structured JSON output and shadow-mode comparison against the rule output
  for a few weeks before flipping over.
- Move from sync-published Pub/Sub to the async publisher to remove the
  blocking `future.result()` call.
- Add a FHIR ingestion adapter (separate service) that pulls
  `ServiceRequest` resources from EHRs and posts them here.
- Add a smoke-test job in CI that hits `/healthz` on the deployed service
  after each release.
