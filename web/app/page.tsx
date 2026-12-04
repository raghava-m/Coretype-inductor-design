"use client";

import { useRef, useState } from "react";
import {
  INTERRUPT_HOT_CHUNKS,
  MIC_RMS_THRESHOLD,
  openMicrophone,
  pcmRms,
  startCapture,
  type Capture,
} from "../lib/audio/capture";
import { startPlayback, type Playback } from "../lib/audio/playback";
import { connectVoiceSocket, type VoiceSocket } from "../lib/ws/client";
import type { ServerEvent } from "../lib/ws/events";

const DESK_ID = "TPA-DESK-01";
const PREFERRED_LANGUAGE = "hinglish";
const WS_URL = process.env.NEXT_PUBLIC_VOICE_WS_URL ?? "";

type Run = {
  stop: () => void;
};

export default function Page() {
  const [status, setStatus] = useState(WS_URL ? "idle" : "error");
  const [detail, setDetail] = useState(WS_URL ? "" : "Set NEXT_PUBLIC_VOICE_WS_URL");
  const runRef = useRef<Run | null>(null);
  const statusRef = useRef(status);
  const playingRef = useRef(false);
  const hotChunks = useRef(0);
  const interruptArmed = useRef(true);

  function resetInterrupt() {
    hotChunks.current = 0;
    interruptArmed.current = true;
  }

  function onServerEvent(event: ServerEvent, playback: Playback) {
    if (event.type === "agent.interrupted" && event.payload.flush_audio) {
      playback.flush();
      playingRef.current = false;
      resetInterrupt();
    }
  }

  async function start() {
    if (runRef.current || !WS_URL) return;
    const ctx = new AudioContext();
    const resumePromise = ctx.resume();
    const micPromise = openMicrophone();
    let stream: MediaStream | null = null;
    let capture: Capture | null = null;
    let playback: Playback | null = null;
    let socket: VoiceSocket | null = null;
    let stopped = false;

    const stop = () => {
      stopped = true;
      capture?.stop();
      playback?.close();
      socket?.close();
      stream?.getTracks().forEach((track) => track.stop());
      void ctx.close();
      void micPromise.catch(() => undefined);
      if (runRef.current?.stop === stop) runRef.current = null;
      playingRef.current = false;
      resetInterrupt();
    };
    runRef.current = { stop };
    statusRef.current = "connecting";
    setStatus("connecting");
    setDetail("");

    try {
      await resumePromise;
      stream = await micPromise;
      if (stopped) {
        stop();
        return;
      }
      playback = await startPlayback(ctx, (playing) => {
        playingRef.current = playing;
        if (!playing) resetInterrupt();
      });
      if (stopped) {
        stop();
        return;
      }
      const sessionId = `sess_${crypto.randomUUID()}`;
      socket = await connectVoiceSocket({
        url: WS_URL,
        sessionId,
        deskId: DESK_ID,
        preferredLanguage: PREFERRED_LANGUAGE,
        onEvent: (event) => {
          if (playback) onServerEvent(event, playback);
        },
        onPcm: (pcm) => playback?.enqueue(pcm),
        onState: (next) => {
          if ((next === "closed" || next === "error") && statusRef.current === "open") {
            stop();
            statusRef.current = "closed";
            setStatus("closed");
            setDetail("");
          }
        },
      });
      if (stopped) {
        stop();
        return;
      }
      capture = await startCapture(ctx, stream, (pcm) => {
        socket?.sendPcm(pcm);
        if (!playingRef.current) {
          resetInterrupt();
          return;
        }
        if (!interruptArmed.current) return;
        if (pcmRms(pcm) >= MIC_RMS_THRESHOLD) {
          hotChunks.current += 1;
          if (hotChunks.current >= INTERRUPT_HOT_CHUNKS) {
            interruptArmed.current = false;
            socket?.sendInterrupt();
          }
        } else {
          hotChunks.current = 0;
        }
      });
      if (stopped) {
        stop();
        return;
      }
      statusRef.current = "open";
      setStatus("open");
      setDetail("Echo mode is playing a short test tone.");
    } catch (err) {
      const wasStopped = stopped;
      stop();
      if (!wasStopped) {
        statusRef.current = "error";
        setStatus("error");
        setDetail(err instanceof Error ? err.message : "start failed");
      }
    }
  }

  function stop() {
    runRef.current?.stop();
    statusRef.current = WS_URL ? "closed" : "error";
    setStatus(statusRef.current);
    setDetail("");
  }

  const running = status === "connecting" || status === "open";

  return (
    <main>
      <h1>Voice desk</h1>
      <p>Microphone audio streams at 16 kHz. Echo mode returns a 24 kHz test tone that flushes on interrupt.</p>
      <p aria-live="polite">
        Status: {status}
        {detail ? ` — ${detail}` : ""}
      </p>
      <p>
        <button type="button" onClick={() => void start()} disabled={!WS_URL || running}>
          Start
        </button>{" "}
        <button type="button" onClick={stop} disabled={!running}>
          Stop
        </button>
      </p>
    </main>
  );
}
