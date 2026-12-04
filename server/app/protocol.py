"""JSON control events. Binary PCM is not parsed or logged here.

This slice does not call calculate_estimate or submit_cashless_preauth.
Bill math stays in calculate_estimate. A submit path must reject a missing,
expired, or reused confirmation token.
"""

from __future__ import annotations

import json
import time
from typing import Any


class ProtocolError(ValueError):
    """A control frame does not match the event schema."""


def parse_control(text: str) -> dict[str, Any]:
    try:
        msg = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError("invalid json") from exc
    if not isinstance(msg, dict):
        raise ProtocolError("control message must be an object")
    _require_envelope(msg)
    payload = msg["payload"]
    event_type = msg["type"]
    if event_type == "session.start":
        _require_session_start(payload)
    elif event_type == "client.interrupt":
        _require_interrupt(payload)
    elif event_type == "client.text_input":
        if not isinstance(payload.get("text"), str):
            raise ProtocolError("text must be a string")
    elif event_type == "session.noise_toggle":
        if not isinstance(payload.get("enabled"), bool) or not isinstance(payload.get("preset"), str):
            raise ProtocolError("invalid noise toggle")
    return msg


def agent_interrupted(session_id: str, *, flush_audio: bool) -> str:
    return json.dumps(
        {
            "type": "agent.interrupted",
            "session_id": session_id,
            "timestamp_ms": int(time.time() * 1000),
            "payload": {"flush_audio": flush_audio},
        },
        separators=(",", ":"),
    )


def _require_envelope(msg: dict[str, Any]) -> None:
    if not isinstance(msg.get("type"), str) or not msg["type"]:
        raise ProtocolError("type must be a string")
    if not isinstance(msg.get("session_id"), str) or not msg["session_id"]:
        raise ProtocolError("session_id must be a string")
    timestamp = msg.get("timestamp_ms")
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
        raise ProtocolError("timestamp_ms must be a number")
    if not isinstance(msg.get("payload"), dict):
        raise ProtocolError("payload must be an object")


def _require_session_start(payload: dict[str, Any]) -> None:
    if not isinstance(payload.get("desk_id"), str) or not payload["desk_id"]:
        raise ProtocolError("desk_id must be a string")
    if not isinstance(payload.get("preferred_language"), str):
        raise ProtocolError("preferred_language must be a string")
    if not isinstance(payload.get("noise_sim_enabled"), bool):
        raise ProtocolError("noise_sim_enabled must be a boolean")


def _require_interrupt(payload: dict[str, Any]) -> None:
    if not isinstance(payload.get("reason"), str) or not payload["reason"]:
        raise ProtocolError("reason must be a string")
