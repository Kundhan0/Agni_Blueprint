"""Event publisher supporting Redis Streams with local fallback for dev/testing."""

from datetime import datetime, timezone
import json
import logging
from typing import Any, Dict, List, Optional

from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)


class BlueprintEventBus:
    """Publishes domain events when blueprints are uploaded, processed, corrected, or verified."""

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.local_events: List[Dict[str, Any]] = []
        self._redis_client = None

    def _get_redis(self):
        if self.settings.EVENT_BUS_BACKEND == "memory":
            return None
        if self._redis_client is not None:
            return self._redis_client
        try:
            import redis

            client = redis.Redis.from_url(
                self.settings.REDIS_URL,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
                decode_responses=True,
            )
            client.ping()
            self._redis_client = client
            return client
        except Exception as exc:
            if self.settings.EVENT_BUS_BACKEND == "redis":
                logger.warning("Redis unavailable in strict redis mode: %s", exc)
            return None

    def publish(self, event_type: str, blueprint_id: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Publish an event to Redis Streams (or in-memory buffer if Redis is unavailable)."""
        event_record = {
            "event_type": event_type,
            "blueprint_id": blueprint_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload or {},
        }

        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                stream_id = redis_client.xadd(
                    self.settings.REDIS_STREAM_NAME,
                    {
                        "event_type": event_type,
                        "blueprint_id": blueprint_id,
                        "timestamp": event_record["timestamp"],
                        "payload": json.dumps(event_record["payload"]),
                    },
                )
                event_record["stream_id"] = stream_id
                event_record["transport"] = "redis_streams"
                return event_record
            except Exception as exc:
                logger.warning("Failed to publish to Redis Streams, falling back to memory: %s", exc)

        event_record["transport"] = "local_memory"
        self.local_events.append(event_record)
        return event_record

    def list_events(self, limit: int = 50, blueprint_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Read recent domain events from Redis Streams (if active) or local memory buffer."""
        redis_client = self._get_redis()
        if redis_client is not None:
            try:
                entries = redis_client.xrevrange(self.settings.REDIS_STREAM_NAME, count=max(1, limit * 2))
                items: List[Dict[str, Any]] = []
                for stream_id, fields in entries:
                    if blueprint_id and fields.get("blueprint_id") != blueprint_id:
                        continue
                    payload_raw = fields.get("payload") or "{}"
                    try:
                        payload_obj = json.loads(payload_raw)
                    except Exception:
                        payload_obj = {"raw": payload_raw}
                    items.append(
                        {
                            "stream_id": stream_id,
                            "event_type": fields.get("event_type"),
                            "blueprint_id": fields.get("blueprint_id"),
                            "timestamp": fields.get("timestamp"),
                            "payload": payload_obj,
                            "transport": "redis_streams",
                        }
                    )
                    if len(items) >= limit:
                        break
                return items
            except Exception as exc:
                logger.warning("Failed to read Redis Streams, returning local events: %s", exc)

        filtered = [
            ev for ev in reversed(self.local_events)
            if not blueprint_id or ev.get("blueprint_id") == blueprint_id
        ]
        return filtered[:limit]


_EVENT_BUS_SINGLETON: Optional[BlueprintEventBus] = None


def get_event_bus(settings: Optional[Settings] = None) -> BlueprintEventBus:
    global _EVENT_BUS_SINGLETON
    if settings is not None:
        return BlueprintEventBus(settings)
    if _EVENT_BUS_SINGLETON is None:
        _EVENT_BUS_SINGLETON = BlueprintEventBus(get_settings())
    return _EVENT_BUS_SINGLETON
