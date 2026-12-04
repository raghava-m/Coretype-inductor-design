# WebSocket Message Schema

All JSON messages sent over the application WebSocket between the browser console and the FastAPI orchestrator include:
- `type`: string event name
- `session_id`: string
- `timestamp_ms`: number (epoch milliseconds)

## Audio frames

PCM is a fixed contract. It is not JSON and it is not base64.

- Transport: binary WebSocket frames only. A binary frame has no JSON envelope.
- Encoding: signed 16-bit little-endian, mono.
- Client to server: 16 kHz, streamed continuously, including silence.
- Server to client: 24 kHz.
- Frame byte length is even, because each sample is two bytes. An odd-length frame is invalid.

JSON control, UI, and telemetry events below are text frames.

## Client -> Server Events

### 1. `session.start`
Starts or configures a TPA desk voice session.
```json
{
  "type": "session.start",
  "session_id": "sess_01",
  "timestamp_ms": 1730000000000,
  "payload": {
    "desk_id": "TPA-DESK-01",
    "preferred_language": "hinglish",
    "noise_sim_enabled": true
  }
}


2. client.interrupt
Notifies the server that the coordinator barged in locally so server-side turn/queue state stays aligned.

JSON
{
  "type": "client.interrupt",
  "session_id": "sess_01",
  "timestamp_ms": 1730000004500,
  "payload": {
    "reason": "user_speech_onset"
  }
}
3. client.text_input
Fallback text message when mic or venue audio is unavailable.

JSON
{
  "type": "client.text_input",
  "session_id": "sess_01",
  "timestamp_ms": 1730000008000,
  "payload": {
    "text": "UHID 44910 ke liye laparoscopic cholecystectomy cashless cover hoga kya?"
  }
}
4. session.noise_toggle
Records whether the simulated ambient noise mixer is active on the client.

JSON
{
  "type": "session.noise_toggle",
  "session_id": "sess_01",
  "timestamp_ms": 1730000009000,
  "payload": {
    "enabled": true,
    "preset": "hospital_counter"
  }
}
Server -> Client Events
1. agent.interrupted
Instructs the browser AudioWorklet to immediately flush its playback ring buffer.

JSON
{
  "type": "agent.interrupted",
  "session_id": "sess_01",
  "timestamp_ms": 1730000004550,
  "payload": {
    "flush_audio": true
  }
}
2. transcript.update
Streams user or assistant transcript lines to the console.

JSON
{
  "type": "transcript.update",
  "session_id": "sess_01",
  "timestamp_ms": 1730000005100,
  "payload": {
    "speaker": "coordinator",
    "language_detected": "hi-en",
    "text": "Haan room rent samajh gaya, bas pre-auth raise kar do.",
    "is_final": true
  }
}
3. telemetry.latency
Updates visible latency counters (ttfb_ms, tool_ms, barge_in_ms).

JSON
{
  "type": "telemetry.latency",
  "session_id": "sess_01",
  "timestamp_ms": 1730000006200,
  "payload": {
    "ttfb_ms": 610,
    "tool_ms": 145,
    "barge_in_ms": 120
  }
}
4. knowledge.citations
Displays policy sections, non-payable rules, or document references used to ground the answer.

JSON
{
  "type": "knowledge.citations",
  "session_id": "sess_01",
  "timestamp_ms": 1730000006250,
  "payload": {
    "citations": [
      {
        "doc_id": "policy_gold_v2",
        "section": "4.2",
        "title": "Specific Disease Waiting Period",
        "snippet": "24-month waiting period applies to cholecystectomy unless waived."
      }
    ]
  }
}
5. tool.audit
Logs every tool execution in the audit panel.

JSON
{
  "type": "tool.audit",
  "session_id": "sess_01",
  "timestamp_ms": 1730000006300,
  "payload": {
    "call_id": "call_101",
    "tool_name": "get_member_policy",
    "status": "success",
    "duration_ms": 110,
    "summary": "Fetched UHID 44910 (active, 38m tenure, room cap INR 5,000/day)"
  }
}
6. ticket.created
Pushes a newly committed cashless pre-authorization ticket to the live ticket table.

JSON
{
  "type": "ticket.created",
  "session_id": "sess_01",
  "timestamp_ms": 1730000012000,
  "payload": {
    "ticket_id": "PREAUTH-2026-4491",
    "uhid": "44910",
    "policy_id": "POL-90044",
    "patient_name": "Ananya Rao",
    "hospital_name": "Sunrise Care Hospital",
    "procedure": "Laparoscopic Cholecystectomy",
    "status": "SUBMITTED_FOR_REVIEW"
  }
}
7. agent.escalate
Displays the human handoff card when an escalation trigger fires.

JSON
{
  "type": "agent.escalate",
  "session_id": "sess_01",
  "timestamp_ms": 1730000018000,
  "payload": {
    "reason": "ambiguous_or_missing_clause",
    "uhid": "44910",
    "summary": "Policy wording has conflicting sub-limit note for robotic assistance; handing off to medical desk.",
    "recommended_next_step": "Senior TPA Reviewer verification"
  }
}
8. sentiment.update (Optional / Cut First if Needed)
JSON
{
  "type": "sentiment.update",
  "session_id": "sess_01",
  "timestamp_ms": 1730000005200,
  "payload": {
    "label": "urgent",
    "note": "Coordinator rushing admission before shift change"
  }
}