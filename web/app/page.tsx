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
import { applyDeskEvent, emptyDesk, sampleServerEvents, type DeskState } from "../lib/desk/view";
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
  const [speaking, setSpeaking] = useState(false);
  const [desk, setDesk] = useState<DeskState>(emptyDesk);
  const runRef = useRef<Run | null>(null);
  const playbackRef = useRef<Playback | null>(null);
  const statusRef = useRef(status);
  const playingRef = useRef(false);
  const hotChunks = useRef(0);
  const interruptArmed = useRef(true);

  function resetInterrupt() {
    hotChunks.current = 0;
    interruptArmed.current = true;
  }

  function applyServerEvent(event: ServerEvent) {
    if (event.type === "agent.interrupted" && event.payload.flush_audio) {
      playbackRef.current?.flush();
      playingRef.current = false;
      setSpeaking(false);
      resetInterrupt();
    }
    setDesk((current) => applyDeskEvent(current, event));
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
      playbackRef.current = null;
      socket?.close();
      stream?.getTracks().forEach((track) => track.stop());
      void ctx.close();
      void micPromise.catch(() => undefined);
      if (runRef.current?.stop === stop) runRef.current = null;
      playingRef.current = false;
      setSpeaking(false);
      resetInterrupt();
    };
    runRef.current = { stop };
    statusRef.current = "connecting";
    setStatus("connecting");
    setDetail("");
    setDesk(emptyDesk);
    setSpeaking(false);

    try {
      await resumePromise;
      stream = await micPromise;
      if (stopped) {
        stop();
        return;
      }
      playback = await startPlayback(ctx, (playing) => {
        playingRef.current = playing;
        setSpeaking(playing);
        if (!playing) resetInterrupt();
      });
      playbackRef.current = playback;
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
          applyServerEvent(event);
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
      setDetail("");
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
  const orb = status === "open" && speaking ? "speaking" : status === "open" ? "listening" : "idle";
  const connection =
    status === "open" ? "Connected" : status === "connecting" ? "Connecting" : status === "closed" ? "Closed" : status === "error" ? "Error" : "Idle";

  return (
    <main className="desk">
      <section className="desk-panel" aria-label="Voice">
        <h1>Voice desk</h1>
        <div className={`orb orb-${orb}`} role="img" aria-label={`Voice ${orb}`}>
          {orb}
        </div>
        <p className="desk-meta" aria-live="polite">
          Connection: {connection}
          {detail ? ` — ${detail}` : ""}
        </p>
        <dl className="latency" aria-live="polite">
          <dt>TTFB</dt>
          <dd>{desk.latency ? `${desk.latency.ttfb_ms} ms` : "—"}</dd>
          <dt>Tool</dt>
          <dd>{desk.latency ? `${desk.latency.tool_ms} ms` : "—"}</dd>
          <dt>Barge-in</dt>
          <dd>{desk.latency ? `${desk.latency.barge_in_ms} ms` : "—"}</dd>
        </dl>
        <div className="desk-actions">
          <button type="button" onClick={() => void start()} disabled={!WS_URL || running}>
            Start
          </button>
          <button type="button" onClick={stop} disabled={!running}>
            Stop
          </button>
          {process.env.NODE_ENV === "development" ? (
            <button
              type="button"
              onClick={() => {
                for (const event of sampleServerEvents()) applyServerEvent(event);
              }}
            >
              Send fake events
            </button>
          ) : null}
        </div>
      </section>
      <section className="desk-panel" aria-label="Transcript">
        <h2>Transcript</h2>
        {desk.lines.length === 0 ? <p className="empty">Transcript lines show up here.</p> : null}
        <ol className="transcript">
          {desk.lines.map((line) =>
            line.kind === "interrupted" ? (
              <li key={line.key} className="line-interrupted">
                Interrupted
              </li>
            ) : (
              <li key={line.key} className={line.partial ? "line-partial" : "line-final"}>
                <span className="speaker">
                  {line.speaker}
                  {line.language ? <span className="language"> · {line.language}</span> : null}
                  {line.partial ? <span className="language"> · partial</span> : null}
                </span>
                {line.text}
              </li>
            ),
          )}
        </ol>
      </section>
    </main>
  );
}
