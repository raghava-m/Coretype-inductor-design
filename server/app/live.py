"""Vertex Gemini Live bridge.

Forwards 16 kHz s16le browser PCM with the documented SDK audio call and
streams model PCM back. No tools. Audio bytes are never logged.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from server.app.protocol import agent_interrupted

log = logging.getLogger("voice.ws")

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system.md"
INPUT_MIME = "audio/pcm;rate=16000"
_USAGE_FIELDS = (
    "prompt_token_count",
    "candidates_token_count",
    "response_token_count",
    "total_token_count",
    "tool_use_prompt_token_count",
    "thoughts_token_count",
    "cached_content_token_count",
    "text_count",
    "image_count",
    "video_duration_seconds",
    "audio_duration_seconds",
)


class AudioGate:
    """Drops in-flight model audio after a flush, and a whole interrupted turn."""

    def __init__(self) -> None:
        self.epoch = 0
        self.suppress = False

    def bump(self) -> None:
        self.epoch += 1


def load_system_prompt() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8").strip()


def _offer(queue: asyncio.Queue, item: object) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(item)
    except asyncio.QueueFull:
        pass


def _drain(queue: asyncio.Queue) -> None:
    while True:
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            return


def _usage_counters(usage: object) -> dict[str, int]:
    found: dict[str, int] = {}
    for name in _USAGE_FIELDS:
        value = getattr(usage, name, None)
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        found[name] = value
    return found


def log_usage(usage: object | None) -> None:
    counters = _usage_counters(usage) if usage is not None else {}
    if counters:
        log.info("live usage %s", counters)
        return
    log.info("usage not provided")


def apply_model_message(
    message: object,
    *,
    session_id: str,
    gate: AudioGate,
    audio_q: asyncio.Queue,
    control_q: asyncio.Queue,
    usage_box: list[object],
) -> bool:
    """Apply one Live server message. Returns true when the browser socket should close."""
    usage = getattr(message, "usage_metadata", None)
    if usage is not None:
        usage_box.clear()
        usage_box.append(usage)

    tool_call = getattr(message, "tool_call", None)
    if tool_call is not None:
        calls = getattr(tool_call, "function_calls", None) or []
        for call in calls:
            name = getattr(call, "name", None)
            if isinstance(name, str) and name:
                log.info("live tool call ignored: %s", name)
            else:
                log.info("live tool call ignored")

    content = getattr(message, "server_content", None)
    if content is not None:
        if getattr(content, "interrupted", None):
            gate.suppress = True
            gate.bump()
            _drain(audio_q)
            _offer(control_q, agent_interrupted(session_id, flush_audio=True))
            if getattr(content, "turn_complete", None):
                gate.suppress = False
        elif getattr(content, "turn_complete", None) and gate.suppress:
            gate.suppress = False
        elif not gate.suppress:
            _forward_model_audio(content, audio_q)

    go_away = getattr(message, "go_away", None)
    if go_away is None:
        return False
    left = getattr(go_away, "time_left", None)
    if isinstance(left, str) and left:
        log.info("live go away time_left=%s", left)
    else:
        log.info("live go away")
    return True


def _forward_model_audio(content: object, audio_q: asyncio.Queue) -> None:
    turn = getattr(content, "model_turn", None)
    parts = getattr(turn, "parts", None) if turn is not None else None
    if not parts:
        return
    for part in parts:
        blob = getattr(part, "inline_data", None)
        data = getattr(blob, "data", None) if blob is not None else None
        if isinstance(data, bytearray):
            data = bytes(data)
        if not isinstance(data, bytes) or not data or len(data) % 2 != 0:
            continue
        _offer(audio_q, data)


def live_connect_config(prompt: str) -> dict:
    from google.genai import types

    return {
        "response_modalities": ["AUDIO"],
        "system_instruction": types.Content(parts=[types.Part(text=prompt)]),
    }


@asynccontextmanager
async def open_live_session(
    project: str,
    location: str,
    model: str,
    prompt: str,
) -> AsyncIterator[object]:
    from google import genai

    client = genai.Client(vertexai=True, project=project, location=location)
    async with client.aio.live.connect(model=model, config=live_connect_config(prompt)) as session:
        yield session


async def _pump_uplink(session: object, uplink: asyncio.Queue, stop: asyncio.Event) -> None:
    from google.genai import types

    try:
        while not stop.is_set():
            try:
                chunk = await asyncio.wait_for(uplink.get(), timeout=0.2)
            except TimeoutError:
                continue
            if stop.is_set() or not chunk:
                continue
            await session.send_realtime_input(  # type: ignore[attr-defined]
                audio=types.Blob(data=chunk, mime_type=INPUT_MIME),
            )
    except asyncio.CancelledError:
        return


async def _cancel(task: asyncio.Task) -> None:
    if task.done():
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, StopAsyncIteration, Exception):
        return


async def _next_message(receive_iter: object, pump: asyncio.Task, stop: asyncio.Event):
    nxt = asyncio.create_task(receive_iter.__anext__())  # type: ignore[attr-defined]
    wait_stop = asyncio.create_task(stop.wait())
    try:
        done, _pending = await asyncio.wait(
            {nxt, pump, wait_stop},
            return_when=asyncio.FIRST_COMPLETED,
        )
    finally:
        await _cancel(wait_stop)
    if stop.is_set() and nxt not in done:
        await _cancel(nxt)
        return "stop", None
    if pump in done and nxt not in done:
        await _cancel(nxt)
        exc = pump.exception()
        if exc is not None:
            raise exc
        return "stop", None
    try:
        return "msg", nxt.result()
    except StopAsyncIteration:
        return "turn", None


async def run_live_session(
    *,
    websocket: object,
    session_id: str,
    uplink: asyncio.Queue,
    audio_q: asyncio.Queue,
    control_q: asyncio.Queue,
    stop: asyncio.Event,
    gate: AudioGate,
    close_session,
) -> None:
    usage_box: list[object] = []
    try:
        prompt = load_system_prompt()
        project = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
        location = os.environ.get("GOOGLE_CLOUD_LOCATION", "").strip()
        model = os.environ.get("LIVE_MODEL_ID", "").strip()
        if not prompt or not project or not location or not model:
            await close_session(websocket, stop, "live mode is not configured")
            return
        async with open_live_session(project, location, model, prompt) as session:
            pump = asyncio.create_task(_pump_uplink(session, uplink, stop))
            try:
                while not stop.is_set():
                    receive_iter = session.receive().__aiter__()
                    while not stop.is_set():
                        kind, message = await _next_message(receive_iter, pump, stop)
                        if kind == "stop":
                            return
                        if kind == "turn":
                            break
                        if apply_model_message(
                            message,
                            session_id=session_id,
                            gate=gate,
                            audio_q=audio_q,
                            control_q=control_q,
                            usage_box=usage_box,
                        ):
                            await close_session(websocket, stop, "live session ended")
                            return
            finally:
                pump.cancel()
                try:
                    await pump
                except (asyncio.CancelledError, Exception):
                    pass
        if not stop.is_set():
            await close_session(websocket, stop, "live session ended")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.info("live session failed: %s", type(exc).__name__)
        await close_session(websocket, stop, "live session failed")
    finally:
        log_usage(usage_box[0] if usage_box else None)
