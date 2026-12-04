import { parseServerEvent, type ServerEvent, type TranscriptUpdate } from "../ws/events";

export type Latency = {
  ttfb_ms: number;
  tool_ms: number;
  barge_in_ms: number;
};

export type TranscriptLine = {
  kind: "transcript";
  key: string;
  speaker: string;
  language: string;
  text: string;
  partial: boolean;
};

export type InterruptedLine = {
  kind: "interrupted";
  key: string;
};

export type DeskLine = TranscriptLine | InterruptedLine;

export type DeskState = {
  lines: DeskLine[];
  latency: Latency | null;
};

export const emptyDesk: DeskState = { lines: [], latency: null };

export function applyDeskEvent(state: DeskState, event: ServerEvent): DeskState {
  if (event.type === "transcript.update") return applyTranscript(state, event);
  if (event.type === "telemetry.latency") {
    return {
      ...state,
      latency: {
        ttfb_ms: event.payload.ttfb_ms,
        tool_ms: event.payload.tool_ms,
        barge_in_ms: event.payload.barge_in_ms,
      },
    };
  }
  if (event.type === "agent.interrupted") {
    return {
      ...state,
      lines: [
        ...state.lines,
        { kind: "interrupted", key: `i-${state.lines.length}-${event.timestamp_ms}` },
      ],
    };
  }
  return state;
}

function applyTranscript(state: DeskState, event: TranscriptUpdate): DeskState {
  const next: TranscriptLine = {
    kind: "transcript",
    key: `t-${state.lines.length}-${event.timestamp_ms}`,
    speaker: event.payload.speaker,
    language: event.payload.language_detected,
    text: event.payload.text,
    partial: !event.payload.is_final,
  };
  const lines = state.lines.slice();
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    const line = lines[index];
    if (line.kind !== "transcript" || !line.partial || line.speaker !== next.speaker) continue;
    lines[index] = { ...next, key: line.key };
    return { ...state, lines };
  }
  lines.push(next);
  return { ...state, lines };
}

const SAMPLE_SESSION = "sess_01";

function envelope(type: string, timestampMs: number, payload: object) {
  return {
    type,
    session_id: SAMPLE_SESSION,
    timestamp_ms: timestampMs,
    payload,
  };
}

export function sampleServerEvents(): ServerEvent[] {
  const raw = [
    envelope("transcript.update", 1730000005000, {
      speaker: "coordinator",
      language_detected: "hi-en",
      text: "Room rent samajh aa raha hai…",
      is_final: false,
    }),
    envelope("transcript.update", 1730000005100, {
      speaker: "coordinator",
      language_detected: "hi-en",
      text: "Haan room rent samajh gaya, bas pre-auth raise kar do.",
      is_final: true,
    }),
    envelope("transcript.update", 1730000005300, {
      speaker: "assistant",
      language_detected: "hi-en",
      text: "Policy wording check kar raha hoon.",
      is_final: false,
    }),
    envelope("telemetry.latency", 1730000006200, {
      ttfb_ms: 610,
      tool_ms: 145,
      barge_in_ms: 120,
    }),
    envelope("knowledge.citations", 1730000006250, {
      citations: [
        {
          doc_id: "policy_gold_v2",
          section: "4.2",
          title: "Specific Disease Waiting Period",
          snippet: "24-month waiting period applies to cholecystectomy unless waived.",
        },
      ],
    }),
    envelope("tool.audit", 1730000006300, {
      call_id: "call_101",
      tool_name: "get_member_policy",
      status: "success",
      duration_ms: 110,
      summary: "Fetched UHID 44910 (active, 38m tenure, room cap INR 5,000/day)",
    }),
    envelope("ticket.created", 1730000012000, {
      ticket_id: "PREAUTH-2026-4491",
      uhid: "44910",
      policy_id: "POL-90044",
      patient_name: "Ananya Rao",
      hospital_name: "Sunrise Care Hospital",
      procedure: "Laparoscopic Cholecystectomy",
      status: "SUBMITTED_FOR_REVIEW",
    }),
    envelope("agent.escalate", 1730000018000, {
      reason: "ambiguous_or_missing_clause",
      uhid: "44910",
      summary: "Policy wording has conflicting sub-limit note for robotic assistance.",
      recommended_next_step: "Senior TPA Reviewer verification",
    }),
    envelope("sentiment.update", 1730000005200, {
      label: "urgent",
      note: "Coordinator rushing admission before shift change",
    }),
    envelope("agent.interrupted", 1730000004550, {
      flush_audio: true,
    }),
  ];
  return raw.flatMap((item) => {
    const parsed = parseServerEvent(JSON.stringify(item));
    return parsed ? [parsed] : [];
  });
}
