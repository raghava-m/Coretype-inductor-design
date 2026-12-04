"""Voice WebSocket.

Echo mode sends a 24 kHz test tone and discards uplink audio. Live mode
forwards 16 kHz s16le PCM to Vertex Gemini Live and streams model audio
back. Audio bytes are never logged.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import struct
import time
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from server.app.live import AudioGate, run_live_session
from server.app.protocol import ProtocolError, agent_interrupted, parse_control

log = logging.getLogger("voice.ws")

SESSION_START_TIMEOUT_S = 5.0
MAX_FRAME_BYTES = 32_768
AUDIO_QUEUE_MAX = 64
CONTROL_QUEUE_MAX = 16
TONE_RATE = 24_000
TONE_FRAME_SAMPLES = 480  # 20 ms at 24 kHz
TONE_FRAMES = 50  # one second
TONE_HZ = 440.0
TONE_AMP = 0.2
DEFAULT_IDLE_S = 30.0
DEFAULT_MAX_SESSION_S = 300.0

app = FastAPI()


def load_root_env() -> None:
    path = Path(__file__).resolve().parents[2] / ".env"
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("#") or "=" not in trimmed:
            continue
        key, value = trimmed.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def _csv_env(name: str) -> set[str]:
    return {item.strip() for item in os.environ.get(name, "").split(",") if item.strip()}


def _live_ready() -> bool:
    return all(
        os.environ.get(name, "").strip()
        for name in ("LIVE_MODEL_ID", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION")
    )


def _positive_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if value <= 0:
        return default
    return value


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


def _sine_frame(phase: float) -> tuple[bytes, float]:
    step = 2.0 * math.pi * TONE_HZ / TONE_RATE
    buf = bytearray(TONE_FRAME_SAMPLES * 2)
    for index in range(TONE_FRAME_SAMPLES):
        sample = int(round(TONE_AMP * 32767.0 * math.sin(phase)))
        if sample > 32767:
            sample = 32767
        elif sample < -32767:
            sample = -32767
        struct.pack_into("<h", buf, index * 2, sample)
        phase += step
    return bytes(buf), phase


async def _stream_tone(
    audio_q: asyncio.Queue,
    stop: asyncio.Event,
    drop_audio: asyncio.Event,
) -> None:
    phase = 0.0
    try:
        for _ in range(TONE_FRAMES):
            if stop.is_set() or drop_audio.is_set():
                return
            frame, phase = _sine_frame(phase)
            if drop_audio.is_set() or stop.is_set():
                return
            _offer(audio_q, frame)
            await asyncio.sleep(TONE_FRAME_SAMPLES / TONE_RATE)
    except asyncio.CancelledError:
        return


async def _write_loop(
    websocket: WebSocket,
    audio_q: asyncio.Queue,
    control_q: asyncio.Queue,
    stop: asyncio.Event,
    drop_audio: asyncio.Event,
    gate: AudioGate | None = None,
) -> None:
    try:
        while not stop.is_set():
            if not control_q.empty():
                await websocket.send_text(control_q.get_nowait())
                continue
            seen = gate.epoch if gate is not None else 0
            try:
                frame = audio_q.get_nowait()
            except asyncio.QueueEmpty:
                await asyncio.sleep(0.005)
                continue
            if drop_audio.is_set() or stop.is_set():
                continue
            if gate is not None and (seen != gate.epoch or gate.suppress):
                continue
            await websocket.send_bytes(frame)
    except asyncio.CancelledError:
        return
    except Exception:
        log.info("writer ended")
        stop.set()


async def _close(websocket: WebSocket, stop: asyncio.Event, reason: str) -> None:
    stop.set()
    log.info("closing: %s", reason)
    try:
        await websocket.close(code=1008, reason=reason)
    except RuntimeError:
        return


def _reject_frame(data: bytes) -> str | None:
    if len(data) > MAX_FRAME_BYTES:
        return "frame too large"
    if len(data) % 2 != 0:
        return "odd-length frame"
    return None


@app.websocket("/ws")
async def voice_socket(websocket: WebSocket) -> None:
    origin = websocket.headers.get("origin")
    if origin not in _csv_env("ALLOWED_ORIGINS"):
        await websocket.close(code=1008, reason="origin not allowed")
        log.info("closing: origin not allowed")
        return

    mode = os.environ.get("VOICE_MODE", "echo").strip().lower() or "echo"
    if mode == "live":
        if not _live_ready():
            await websocket.close(code=1008, reason="live mode is not configured")
            log.info("closing: live mode is not configured")
            return
    elif mode != "echo":
        await websocket.close(code=1008, reason="invalid voice mode")
        log.info("closing: invalid voice mode")
        return

    await websocket.accept()
    stop = asyncio.Event()
    try:
        incoming = await asyncio.wait_for(websocket.receive(), timeout=SESSION_START_TIMEOUT_S)
    except TimeoutError:
        await _close(websocket, stop, "session.start timeout")
        return
    except WebSocketDisconnect:
        return

    if incoming.get("type") == "websocket.disconnect":
        return
    text = incoming.get("text")
    if not isinstance(text, str):
        await _close(websocket, stop, "session.start required")
        return
    if len(text.encode("utf-8")) > MAX_FRAME_BYTES:
        await _close(websocket, stop, "frame too large")
        return
    try:
        started = parse_control(text)
    except ProtocolError:
        await _close(websocket, stop, "invalid control message")
        return
    if started["type"] != "session.start":
        await _close(websocket, stop, "session.start required")
        return

    session_id = started["session_id"]
    log.info("session started")
    audio_q: asyncio.Queue = asyncio.Queue(maxsize=AUDIO_QUEUE_MAX)
    control_q: asyncio.Queue = asyncio.Queue(maxsize=CONTROL_QUEUE_MAX)
    drop_audio = asyncio.Event()
    gate = AudioGate() if mode == "live" else None
    uplink: asyncio.Queue | None = asyncio.Queue(maxsize=AUDIO_QUEUE_MAX) if mode == "live" else None
    tasks = [
        asyncio.create_task(_write_loop(websocket, audio_q, control_q, stop, drop_audio, gate)),
    ]
    if mode == "live":
        tasks.append(
            asyncio.create_task(
                run_live_session(
                    websocket=websocket,
                    session_id=session_id,
                    uplink=uplink,
                    audio_q=audio_q,
                    control_q=control_q,
                    stop=stop,
                    gate=gate,
                    close_session=_close,
                )
            )
        )
    else:
        tasks.append(asyncio.create_task(_stream_tone(audio_q, stop, drop_audio)))
    idle_s = _positive_float("IDLE_TIMEOUT_SECONDS", DEFAULT_IDLE_S)
    max_session_s = _positive_float("MAX_SESSION_SECONDS", DEFAULT_MAX_SESSION_S)
    session_started = time.monotonic()

    try:
        while not stop.is_set():
            elapsed = time.monotonic() - session_started
            if elapsed >= max_session_s:
                await _close(websocket, stop, "max session")
                break
            timeout = min(idle_s, max_session_s - elapsed)
            try:
                incoming = await asyncio.wait_for(websocket.receive(), timeout=timeout)
            except TimeoutError:
                elapsed = time.monotonic() - session_started
                reason = "max session" if elapsed >= max_session_s - 0.05 else "idle timeout"
                await _close(websocket, stop, reason)
                break
            except WebSocketDisconnect:
                break

            if incoming.get("type") == "websocket.disconnect":
                break
            raw_bytes = incoming.get("bytes")
            if isinstance(raw_bytes, bytes):
                reason = _reject_frame(raw_bytes)
                if reason:
                    await _close(websocket, stop, reason)
                    break
                if uplink is not None and raw_bytes:
                    _offer(uplink, raw_bytes)
                continue
            raw_text = incoming.get("text")
            if not isinstance(raw_text, str):
                continue
            if len(raw_text.encode("utf-8")) > MAX_FRAME_BYTES:
                await _close(websocket, stop, "frame too large")
                break
            try:
                msg = parse_control(raw_text)
            except ProtocolError:
                await _close(websocket, stop, "invalid control message")
                break
            if msg["session_id"] != session_id:
                await _close(websocket, stop, "session mismatch")
                break
            if msg["type"] == "client.interrupt":
                log.info("client interrupt")
                if gate is None:
                    drop_audio.set()
                else:
                    gate.bump()
                _drain(audio_q)
                _offer(control_q, agent_interrupted(session_id, flush_audio=True))
    finally:
        stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


load_root_env()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, ws_max_size=MAX_FRAME_BYTES)
