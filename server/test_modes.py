"""Echo and live mode checks. These tests never open a real Live socket."""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace

import uvicorn
import websockets
import websockets.exceptions

from server.app.live import (
    AudioGate,
    apply_model_message,
    live_connect_config,
    load_system_prompt,
    log_usage,
)
from server.app.main import app
from server.app.protocol import agent_interrupted

ORIGIN = "http://127.0.0.1:3000"
PCM = b"\xab\xcd" * 8


def _start(payload: dict) -> str:
    return json.dumps(
        {
            "type": "session.start",
            "session_id": "desk-1",
            "timestamp_ms": 1,
            "payload": payload,
        }
    )


def _interrupt() -> str:
    return json.dumps(
        {
            "type": "client.interrupt",
            "session_id": "desk-1",
            "timestamp_ms": 2,
            "payload": {"reason": "user_speech_onset"},
        }
    )


def _content(data: bytes, *, interrupted: bool = False, turn_complete: bool = False):
    return SimpleNamespace(
        model_turn=SimpleNamespace(parts=[SimpleNamespace(inline_data=SimpleNamespace(data=data))]),
        interrupted=interrupted,
        turn_complete=turn_complete,
    )


def _message(**kwargs):
    base = {
        "server_content": None,
        "usage_metadata": None,
        "tool_call": None,
        "go_away": None,
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


class _Server:
    def __init__(self) -> None:
        self._uvicorn = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", ws_max_size=32768)
        )
        # port 0 is not supported by uvicorn's config the same way; bind via a socket.
        self.port = 0
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        import socket

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        self._uvicorn.config.port = self.port
        self._thread = threading.Thread(target=self._uvicorn.run, daemon=True)
        self._thread.start()
        deadline = time.time() + 5
        while time.time() < deadline and not self._uvicorn.started:
            time.sleep(0.02)
        if not self._uvicorn.started:
            raise RuntimeError("uvicorn did not start")

    def stop(self) -> None:
        self._uvicorn.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5)


class LiveMessageTests(unittest.TestCase):
    def test_prompt_is_the_placeholder(self) -> None:
        self.assertEqual(
            load_system_prompt(),
            "You are a voice co-pilot for a TPA hospital-desk coordinator. "
            "Reply in the coordinator's language. Do not call tools. Do not calculate amounts.",
        )

    def test_config_is_audio_and_text_instruction_only(self) -> None:
        config = live_connect_config("stay in text")
        self.assertEqual(set(config), {"response_modalities", "system_instruction"})
        self.assertEqual(config["response_modalities"], ["AUDIO"])
        instruction = config["system_instruction"]
        self.assertIsNone(instruction.role)
        self.assertEqual(instruction.parts[0].text, "stay in text")

    def test_interrupted_audio_is_dropped_until_turn_complete(self) -> None:
        gate = AudioGate()
        audio_q: asyncio.Queue = asyncio.Queue()
        control_q: asyncio.Queue = asyncio.Queue()
        usage: list[object] = []
        apply_model_message(
            _message(server_content=_content(b"\x11\x00", interrupted=True)),
            session_id="desk-1",
            gate=gate,
            audio_q=audio_q,
            control_q=control_q,
            usage_box=usage,
        )
        self.assertTrue(gate.suppress)
        self.assertTrue(audio_q.empty())
        event = json.loads(control_q.get_nowait())
        self.assertEqual(event["type"], "agent.interrupted")
        self.assertTrue(event["payload"]["flush_audio"])
        apply_model_message(
            _message(server_content=_content(b"\x22\x00")),
            session_id="desk-1",
            gate=gate,
            audio_q=audio_q,
            control_q=control_q,
            usage_box=usage,
        )
        self.assertTrue(audio_q.empty())
        apply_model_message(
            _message(server_content=_content(b"\x33\x00", turn_complete=True)),
            session_id="desk-1",
            gate=gate,
            audio_q=audio_q,
            control_q=control_q,
            usage_box=usage,
        )
        self.assertFalse(gate.suppress)
        self.assertTrue(audio_q.empty())
        apply_model_message(
            _message(server_content=_content(b"\x44\x00")),
            session_id="desk-1",
            gate=gate,
            audio_q=audio_q,
            control_q=control_q,
            usage_box=usage,
        )
        self.assertEqual(audio_q.get_nowait(), b"\x44\x00")

    def test_interrupted_and_turn_complete_on_one_message(self) -> None:
        gate = AudioGate()
        audio_q: asyncio.Queue = asyncio.Queue()
        control_q: asyncio.Queue = asyncio.Queue()
        apply_model_message(
            _message(server_content=_content(b"\x11\x00", interrupted=True, turn_complete=True)),
            session_id="desk-1",
            gate=gate,
            audio_q=audio_q,
            control_q=control_q,
            usage_box=[],
        )
        self.assertFalse(gate.suppress)
        self.assertTrue(audio_q.empty())

    def test_tool_call_is_logged_by_name_and_not_run(self) -> None:
        gate = AudioGate()
        audio_q: asyncio.Queue = asyncio.Queue()
        control_q: asyncio.Queue = asyncio.Queue()
        usage = SimpleNamespace(prompt_token_count=3, response_token_count=4, total_token_count=7)
        message = _message(
            usage_metadata=usage,
            tool_call=SimpleNamespace(
                function_calls=[SimpleNamespace(name="calculate_estimate", args={"amount": 10})]
            ),
        )
        with self.assertLogs("voice.ws", level="INFO") as captured:
            closed = apply_model_message(
                message,
                session_id="desk-1",
                gate=gate,
                audio_q=audio_q,
                control_q=control_q,
                usage_box=[],
            )
            log_usage(usage)
        self.assertFalse(closed)
        text = "\n".join(captured.output)
        self.assertIn("live tool call ignored: calculate_estimate", text)
        self.assertNotIn("amount", text)
        self.assertIn("prompt_token_count", text)
        self.assertIn("response_token_count", text)
        self.assertNotIn("10", text)

    def test_go_away_logs_time_left_only(self) -> None:
        with self.assertLogs("voice.ws", level="INFO") as captured:
            closed = apply_model_message(
                _message(go_away=SimpleNamespace(time_left="10s")),
                session_id="desk-1",
                gate=AudioGate(),
                audio_q=asyncio.Queue(),
                control_q=asyncio.Queue(),
                usage_box=[],
            )
        self.assertTrue(closed)
        self.assertIn("time_left=10s", "\n".join(captured.output))

    def test_missing_usage_is_logged_without_a_guess(self) -> None:
        with self.assertLogs("voice.ws", level="INFO") as captured:
            log_usage(None)
        self.assertIn("usage not provided", "\n".join(captured.output))

    def test_odd_model_audio_is_skipped(self) -> None:
        audio_q: asyncio.Queue = asyncio.Queue()
        apply_model_message(
            _message(server_content=_content(b"\x01\x02\x03")),
            session_id="desk-1",
            gate=AudioGate(),
            audio_q=audio_q,
            control_q=asyncio.Queue(),
            usage_box=[],
        )
        self.assertTrue(audio_q.empty())


class SocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {
            name: os.environ.get(name)
            for name in (
                "VOICE_MODE",
                "ALLOWED_ORIGINS",
                "IDLE_TIMEOUT_SECONDS",
                "MAX_SESSION_SECONDS",
                "LIVE_MODEL_ID",
                "GOOGLE_CLOUD_PROJECT",
                "GOOGLE_CLOUD_LOCATION",
            )
        }
        os.environ["ALLOWED_ORIGINS"] = ORIGIN
        os.environ["IDLE_TIMEOUT_SECONDS"] = "30"
        os.environ["MAX_SESSION_SECONDS"] = "300"
        self.server = _Server()
        self.server.start()
        self.opened = 0

    def tearDown(self) -> None:
        self.server.stop()
        for name, value in self._saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _url(self) -> str:
        return f"ws://127.0.0.1:{self.server.port}/ws"

    def test_echo_still_sends_the_tone(self) -> None:
        os.environ["VOICE_MODE"] = "echo"
        os.environ["LIVE_MODEL_ID"] = "unused-model"
        os.environ["GOOGLE_CLOUD_PROJECT"] = "unused-project"
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us-central1"

        async def run() -> None:
            import server.app.live as live

            @asynccontextmanager
            async def fail_open(*_args, **_kwargs):
                self.opened += 1
                yield None

            original = live.open_live_session
            live.open_live_session = fail_open
            try:
                async with websockets.connect(self._url(), additional_headers={"Origin": ORIGIN}) as ws:
                    await ws.send(
                        _start(
                            {
                                "desk_id": "TPA-DESK-01",
                                "preferred_language": "hinglish",
                                "noise_sim_enabled": False,
                            }
                        )
                    )
                    frame = await asyncio.wait_for(ws.recv(), timeout=2)
                    self.assertIsInstance(frame, bytes)
                    self.assertEqual(len(frame), 960)
                    await ws.send(_interrupt())
                    while True:
                        msg = await asyncio.wait_for(ws.recv(), timeout=2)
                        if isinstance(msg, str):
                            body = json.loads(msg)
                            break
                        self.assertEqual(len(msg), 960)
                    self.assertEqual(body["type"], "agent.interrupted")
                    self.assertTrue(body["payload"]["flush_audio"])
                    self.assertEqual(body["session_id"], "desk-1")
            finally:
                live.open_live_session = original

        asyncio.run(run())
        self.assertEqual(self.opened, 0)

    def test_live_idle_timeout_still_closes(self) -> None:
        os.environ["VOICE_MODE"] = "live"
        os.environ["IDLE_TIMEOUT_SECONDS"] = "0.4"
        os.environ["LIVE_MODEL_ID"] = "model-from-env"
        os.environ["GOOGLE_CLOUD_PROJECT"] = "desk-project"
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us-central1"

        class QuietSession:
            def __init__(self) -> None:
                self.inbox: asyncio.Queue = asyncio.Queue()

            async def send_realtime_input(self, *, audio) -> None:
                return

            def receive(self):
                return self._iter()

            async def _iter(self):
                item = await self.inbox.get()
                if item is not None:
                    yield item

        @asynccontextmanager
        async def fake_open(*_args, **_kwargs):
            self.opened += 1
            yield QuietSession()

        async def run() -> None:
            import server.app.live as live

            original = live.open_live_session
            live.open_live_session = fake_open
            try:
                async with websockets.connect(self._url(), additional_headers={"Origin": ORIGIN}) as ws:
                    await ws.send(
                        _start(
                            {
                                "desk_id": "TPA-DESK-01",
                                "preferred_language": "hinglish",
                                "noise_sim_enabled": False,
                            }
                        )
                    )
                    with self.assertRaises(websockets.exceptions.ConnectionClosed) as caught:
                        while True:
                            await asyncio.wait_for(ws.recv(), timeout=2)
                    reason = ""
                    if caught.exception.rcvd is not None:
                        reason = caught.exception.rcvd.reason
                    self.assertIn("idle timeout", reason)
            finally:
                live.open_live_session = original

        asyncio.run(run())
        self.assertEqual(self.opened, 1)

    def test_live_connect_failure_does_not_fall_back_to_echo(self) -> None:
        os.environ["VOICE_MODE"] = "live"
        os.environ["LIVE_MODEL_ID"] = "model-from-env"
        os.environ["GOOGLE_CLOUD_PROJECT"] = "desk-project"
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us-central1"

        @asynccontextmanager
        async def fail_open(*_args, **_kwargs):
            self.opened += 1
            raise RuntimeError("secret-token")
            yield None

        async def run() -> None:
            import server.app.live as live

            original = live.open_live_session
            live.open_live_session = fail_open
            try:
                async with websockets.connect(self._url(), additional_headers={"Origin": ORIGIN}) as ws:
                    await ws.send(
                        _start(
                            {
                                "desk_id": "TPA-DESK-01",
                                "preferred_language": "hinglish",
                                "noise_sim_enabled": False,
                            }
                        )
                    )
                    with self.assertRaises(websockets.exceptions.ConnectionClosed) as caught:
                        while True:
                            msg = await asyncio.wait_for(ws.recv(), timeout=2)
                            self.assertNotIsInstance(msg, bytes)
                    reason = caught.exception.rcvd.reason if caught.exception.rcvd is not None else ""
                    self.assertIn("live session failed", reason)
            finally:
                live.open_live_session = original

        with self.assertLogs("voice.ws", level="INFO") as captured:
            asyncio.run(run())
        text = "\n".join(captured.output)
        self.assertIn("RuntimeError", text)
        self.assertNotIn("secret-token", text)
        self.assertEqual(self.opened, 1)

    def test_live_missing_env_does_not_open_a_session(self) -> None:
        os.environ["VOICE_MODE"] = "live"
        os.environ["LIVE_MODEL_ID"] = ""
        os.environ["GOOGLE_CLOUD_PROJECT"] = "unused-project"
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us-central1"

        async def run() -> None:
            with self.assertRaises((websockets.exceptions.InvalidStatus, OSError)):
                async with websockets.connect(self._url(), additional_headers={"Origin": ORIGIN}):
                    pass

        asyncio.run(run())
        self.assertEqual(self.opened, 0)

    def test_live_forwards_pcm_and_flushes_on_interruption(self) -> None:
        os.environ["VOICE_MODE"] = "live"
        os.environ["LIVE_MODEL_ID"] = "model-from-env"
        os.environ["GOOGLE_CLOUD_PROJECT"] = "desk-project"
        os.environ["GOOGLE_CLOUD_LOCATION"] = "us-central1"
        holder: dict = {}

        class FakeSession:
            def __init__(self) -> None:
                self.sent: list[tuple[str, bytes]] = []
                self.inbox: asyncio.Queue = asyncio.Queue()
                self.loop = asyncio.get_running_loop()

            async def send_realtime_input(self, *, audio) -> None:
                self.sent.append((audio.mime_type, bytes(audio.data)))

            def receive(self):
                return self._iter()

            async def _iter(self):
                while True:
                    item = await self.inbox.get()
                    if item is None:
                        return
                    yield item
                    content = getattr(item, "server_content", None)
                    if content is not None and getattr(content, "turn_complete", False):
                        return

        @asynccontextmanager
        async def fake_open(project, location, model, prompt):
            self.opened += 1
            holder["args"] = (project, location, model, prompt)
            holder["session"] = FakeSession()
            yield holder["session"]

        def push(item) -> None:
            session = holder["session"]
            asyncio.run_coroutine_threadsafe(session.inbox.put(item), session.loop).result(timeout=2)

        async def run() -> None:
            import server.app.live as live

            original = live.open_live_session
            live.open_live_session = fake_open
            try:
                async with websockets.connect(self._url(), additional_headers={"Origin": ORIGIN}) as ws:
                    await ws.send(
                        _start(
                            {
                                "desk_id": "TPA-DESK-01",
                                "preferred_language": "hinglish",
                                "noise_sim_enabled": False,
                            }
                        )
                    )
                    deadline = time.time() + 2
                    while "session" not in holder and time.time() < deadline:
                        await asyncio.sleep(0.02)
                    self.assertIn("session", holder)
                    await ws.send(PCM)
                    deadline = time.time() + 2
                    while not holder["session"].sent and time.time() < deadline:
                        await asyncio.sleep(0.02)
                    self.assertEqual(holder["session"].sent[0][0], "audio/pcm;rate=16000")
                    self.assertEqual(holder["session"].sent[0][1], PCM)

                    push(_message(server_content=_content(b"\x11\x00")))
                    first = await asyncio.wait_for(ws.recv(), timeout=2)
                    self.assertEqual(first, b"\x11\x00")

                    await ws.send(_interrupt())
                    event = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                    self.assertEqual(event["type"], "agent.interrupted")
                    self.assertTrue(event["payload"]["flush_audio"])

                    push(_message(server_content=_content(b"\x22\x00")))
                    second = await asyncio.wait_for(ws.recv(), timeout=2)
                    self.assertEqual(second, b"\x22\x00")

                    push(_message(server_content=_content(b"\x33\x00", interrupted=True)))
                    event = json.loads(await asyncio.wait_for(ws.recv(), timeout=2))
                    self.assertTrue(event["payload"]["flush_audio"])
                    push(_message(server_content=_content(b"\x44\x00")))
                    push(_message(server_content=_content(b"\x00\x00", turn_complete=True)))
                    push(_message(server_content=_content(b"\x55\x00")))
                    third = await asyncio.wait_for(ws.recv(), timeout=2)
                    self.assertEqual(third, b"\x55\x00")

                    usage = SimpleNamespace(prompt_token_count=9, total_token_count=9)
                    push(
                        _message(
                            usage_metadata=usage,
                            tool_call=SimpleNamespace(
                                function_calls=[SimpleNamespace(name="calculate_estimate", args={"amount": 10})]
                            ),
                        )
                    )
                    push(_message(go_away=SimpleNamespace(time_left="5s")))
                    with self.assertRaises(websockets.exceptions.ConnectionClosed):
                        while True:
                            extra = await asyncio.wait_for(ws.recv(), timeout=2)
                            self.assertNotIn(extra, (b"\x33\x00", b"\x44\x00", PCM))
            finally:
                live.open_live_session = original

        with self.assertLogs("voice.ws", level="INFO") as captured:
            asyncio.run(run())
        text = "\n".join(captured.output)
        self.assertEqual(holder["args"][2], "model-from-env")
        self.assertIn("live tool call ignored: calculate_estimate", text)
        self.assertNotIn("amount", text)
        self.assertIn("prompt_token_count", text)
        self.assertIn("time_left=5s", text)
        self.assertNotIn(PCM.hex(), text)
        self.assertNotIn("live mode is not available", text)
        self.assertEqual(agent_interrupted("desk-1", flush_audio=True).count("flush_audio"), 1)


if __name__ == "__main__":
    unittest.main()
