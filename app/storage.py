"""
Cloud storage + messaging clients.

We use Firestore for persistence and Pub/Sub for downstream events
(e.g. notifying the patient, alerting the coordinator on STAT cases).

Both clients have an in-memory fake mode controlled by the LOCAL_MODE env
variable. This lets the service run without GCP credentials — useful for
local dev, CI, and demos.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

LOCAL_MODE = os.environ.get("LOCAL_MODE", "true").lower() == "true"
PROJECT_ID = os.environ.get("GCP_PROJECT", "local-dev")
REFERRALS_COLLECTION = "referrals"
REFERRAL_EVENTS_TOPIC = "referral-events"


# --------------------------------------------------------------------------- #
# Firestore                                                                   #
# --------------------------------------------------------------------------- #

class _InMemoryFirestore:
    """A tiny dict-backed fake of the bits of Firestore we use."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict]] = {}

    async def write(self, collection: str, doc_id: str, data: dict) -> None:
        self._data.setdefault(collection, {})[doc_id] = data
        logger.info("[fake-firestore] wrote %s/%s", collection, doc_id)

    async def read(self, collection: str, doc_id: str) -> Optional[dict]:
        return self._data.get(collection, {}).get(doc_id)

    async def query_by_field(
        self, collection: str, field: str, value: Any
    ) -> list[dict]:
        return [
            doc
            for doc in self._data.get(collection, {}).values()
            if doc.get(field) == value
        ]


class _FirestoreClient:
    """Wraps the async Firestore SDK with a uniform interface."""

    def __init__(self) -> None:
        from google.cloud.firestore_v1 import AsyncClient  # imported lazily
        self._client = AsyncClient(project=PROJECT_ID)

    async def write(self, collection: str, doc_id: str, data: dict) -> None:
        await self._client.collection(collection).document(doc_id).set(data)

    async def read(self, collection: str, doc_id: str) -> Optional[dict]:
        snap = await self._client.collection(collection).document(doc_id).get()
        return snap.to_dict() if snap.exists else None

    async def query_by_field(
        self, collection: str, field: str, value: Any
    ) -> list[dict]:
        stream = self._client.collection(collection).where(field, "==", value).stream()
        return [snap.to_dict() async for snap in stream]


def get_firestore():
    """Return either the real or fake client based on LOCAL_MODE."""
    if LOCAL_MODE:
        return _InMemoryFirestore()
    return _FirestoreClient()


# --------------------------------------------------------------------------- #
# Pub/Sub                                                                     #
# --------------------------------------------------------------------------- #

class _InMemoryPubSub:
    def __init__(self) -> None:
        self.published: list[tuple[str, dict]] = []

    async def publish(self, topic: str, payload: dict) -> str:
        message_id = str(uuid.uuid4())
        self.published.append((topic, payload))
        logger.info("[fake-pubsub] published to %s: %s", topic, payload)
        return message_id


class _PubSubClient:
    def __init__(self) -> None:
        from google.cloud import pubsub_v1
        self._publisher = pubsub_v1.PublisherClient()

    async def publish(self, topic: str, payload: dict) -> str:
        topic_path = self._publisher.topic_path(PROJECT_ID, topic)
        data = json.dumps(payload).encode("utf-8")
        future = self._publisher.publish(topic_path, data)
        # In a real async path we would wrap this in asyncio.to_thread or use
        # the async publisher. Kept simple here for clarity.
        return future.result(timeout=10.0)


def get_pubsub():
    if LOCAL_MODE:
        return _InMemoryPubSub()
    return _PubSubClient()


# --------------------------------------------------------------------------- #
# Helpers                                                                     #
# --------------------------------------------------------------------------- #

def new_referral_id() -> str:
    return f"ref_{uuid.uuid4().hex[:12]}"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
