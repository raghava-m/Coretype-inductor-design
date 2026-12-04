# System Architecture

## Overview
The system is a real-time, bidirectional voice co-pilot connecting a browser-based TPA desk console to a FastAPI + Google ADK orchestrator on Cloud Run, backed by Gemini Live, Firestore, and a lightweight clause/non-payables search index.

## Component Flow (In Words)

1. **Browser Console (Next.js + Web Audio API)**
   - Captures microphone input via an `AudioWorklet` as 16 kHz PCM chunks and applies browser noise suppression and echo cancellation.
   - Supports an **Ambient Noise Toggle** that mixes simulated hospital counter noise into the mic input stream (used with headphones to avoid speaker feedback loops).
   - Plays back 24 kHz PCM audio chunks through a flushable ring buffer. When an interruption event arrives, the buffer clears immediately so speech stops without lag.
   - Renders the live transcript, TTFB and tool latency counters, cited policy clauses, tool audit log, escalation handoff card, live ticket table, and a text-input fallback.

2. **Voice Orchestrator (FastAPI + Google ADK on Cloud Run)**
   - Deployed with session affinity and `min-instances=1` during active testing/demos to reduce cold starts and keep WebSocket state sticky.
   - Runs concurrent upstream and downstream async tasks (`LiveRequestQueue` / `asyncio.gather`) so incoming audio, outgoing audio/events, and tool execution do not block one another.
   - Enforces system instructions requiring vernacular/code-switched speech to be normalized into English search terms for document lookups while replying in the coordinator's language.
   - Pushes UI telemetry (`latency`, `citations`, `tool_audit`, `tickets`, `escalation`, `transcript`, optional `sentiment`) over the WebSocket alongside model audio.

3. **Gemini Live Session**
   - Maintains a stateful real-time voice session over WebSocket (`gemini-live-2.5-flash-native-audio` or verified project Live model) with automatic VAD and barge-in support.
   - Fires `get_member_policy` and `search_health_policy_clauses` in parallel when appropriate, paired with a brief spoken acknowledgement so perceived wait time stays low.

4. **Data, Clause Search & Deterministic Tools**
   - **Firestore:** Stores ~20 mock patients/policies, network hospital flags, and created pre-auth tickets.
   - **Clause & Non-Payables Index:** A small hybrid index (BM25 + embeddings) over two policy documents and the non-payables list, returning exact section numbers and clause text.
   - **Deterministic Python Math & Token Gate:** `calculate_estimate` computes room-rent proportionate deductions deterministically; `prepare_cashless_preauth` issues a single-use, expiring `confirmation_token` bound to `(uhid, policy_id, hospital_id, procedure)` that `submit_cashless_preauth` validates before writing a ticket.