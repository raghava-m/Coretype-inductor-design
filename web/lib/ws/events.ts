export type SessionStart = {
  type: "session.start";
  session_id: string;
  timestamp_ms: number;
  payload: {
    desk_id: string;
    preferred_language: string;
    noise_sim_enabled: boolean;
  };
};

export type ClientInterrupt = {
  type: "client.interrupt";
  session_id: string;
  timestamp_ms: number;
  payload: {
    reason: string;
  };
};

export type AgentInterrupted = {
  type: "agent.interrupted";
  session_id: string;
  timestamp_ms: number;
  payload: {
    flush_audio: boolean;
  };
};

export type TranscriptUpdate = {
  type: "transcript.update";
  session_id: string;
  timestamp_ms: number;
  payload: {
    speaker: string;
    language_detected: string;
    text: string;
    is_final: boolean;
  };
};

export type TelemetryLatency = {
  type: "telemetry.latency";
  session_id: string;
  timestamp_ms: number;
  payload: {
    ttfb_ms: number;
    tool_ms: number;
    barge_in_ms: number;
  };
};

export type KnowledgeCitations = {
  type: "knowledge.citations";
  session_id: string;
  timestamp_ms: number;
  payload: {
    citations: Array<{
      doc_id: string;
      section: string;
      title: string;
      snippet: string;
    }>;
  };
};

export type ToolAudit = {
  type: "tool.audit";
  session_id: string;
  timestamp_ms: number;
  payload: {
    call_id: string;
    tool_name: string;
    status: string;
    duration_ms: number;
    summary: string;
  };
};

export type TicketCreated = {
  type: "ticket.created";
  session_id: string;
  timestamp_ms: number;
  payload: {
    ticket_id: string;
    uhid: string;
    policy_id: string;
    patient_name: string;
    hospital_name: string;
    procedure: string;
    status: string;
  };
};

export type AgentEscalate = {
  type: "agent.escalate";
  session_id: string;
  timestamp_ms: number;
  payload: {
    reason: string;
    uhid: string;
    summary: string;
    recommended_next_step: string;
  };
};

export type SentimentUpdate = {
  type: "sentiment.update";
  session_id: string;
  timestamp_ms: number;
  payload: {
    label: string;
    note: string;
  };
};

export type ServerEvent =
  | AgentInterrupted
  | TranscriptUpdate
  | TelemetryLatency
  | KnowledgeCitations
  | ToolAudit
  | TicketCreated
  | AgentEscalate
  | SentimentUpdate;

type PayloadCheck = (payload: Record<string, unknown>) => boolean;

const payloadChecks: Record<string, PayloadCheck> = {
  "agent.interrupted": (payload) => typeof payload.flush_audio === "boolean",
  "transcript.update": (payload) =>
    typeof payload.speaker === "string" &&
    typeof payload.language_detected === "string" &&
    typeof payload.text === "string" &&
    typeof payload.is_final === "boolean",
  "telemetry.latency": (payload) =>
    typeof payload.ttfb_ms === "number" &&
    typeof payload.tool_ms === "number" &&
    typeof payload.barge_in_ms === "number",
  "knowledge.citations": (payload) => Array.isArray(payload.citations),
  "tool.audit": (payload) =>
    typeof payload.call_id === "string" &&
    typeof payload.tool_name === "string" &&
    typeof payload.status === "string" &&
    typeof payload.duration_ms === "number" &&
    typeof payload.summary === "string",
  "ticket.created": (payload) =>
    typeof payload.ticket_id === "string" &&
    typeof payload.uhid === "string" &&
    typeof payload.policy_id === "string" &&
    typeof payload.patient_name === "string" &&
    typeof payload.hospital_name === "string" &&
    typeof payload.procedure === "string" &&
    typeof payload.status === "string",
  "agent.escalate": (payload) =>
    typeof payload.reason === "string" &&
    typeof payload.uhid === "string" &&
    typeof payload.summary === "string" &&
    typeof payload.recommended_next_step === "string",
  "sentiment.update": (payload) => typeof payload.label === "string" && typeof payload.note === "string",
};

export function sessionStart(
  sessionId: string,
  deskId: string,
  preferredLanguage: string,
): SessionStart {
  return {
    type: "session.start",
    session_id: sessionId,
    timestamp_ms: Date.now(),
    payload: {
      desk_id: deskId,
      preferred_language: preferredLanguage,
      noise_sim_enabled: false,
    },
  };
}

export function clientInterrupt(sessionId: string): ClientInterrupt {
  return {
    type: "client.interrupt",
    session_id: sessionId,
    timestamp_ms: Date.now(),
    payload: { reason: "user_speech_onset" },
  };
}

export function parseServerEvent(raw: string): ServerEvent | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object") return null;
  const msg = parsed as Record<string, unknown>;
  if (typeof msg.type !== "string" || typeof msg.session_id !== "string") return null;
  if (typeof msg.timestamp_ms !== "number" || Number.isNaN(msg.timestamp_ms)) return null;
  if (!msg.payload || typeof msg.payload !== "object") return null;
  const check = payloadChecks[msg.type];
  if (!check) return null;
  if (!check(msg.payload as Record<string, unknown>)) return null;
  return msg as ServerEvent;
}
