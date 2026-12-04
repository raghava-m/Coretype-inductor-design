import { clientInterrupt, parseServerEvent, sessionStart, type ServerEvent } from "./events";

export type SocketState = "connecting" | "open" | "closed" | "error";

export type VoiceSocket = {
  sendPcm: (pcm: Int16Array) => void;
  sendInterrupt: () => void;
  close: () => void;
};

export function connectVoiceSocket(options: {
  url: string;
  sessionId: string;
  deskId: string;
  preferredLanguage: string;
  onEvent: (event: ServerEvent) => void;
  onPcm: (pcm: ArrayBuffer) => void;
  onState: (state: SocketState) => void;
}): Promise<VoiceSocket> {
  const { url, sessionId, deskId, preferredLanguage, onEvent, onPcm, onState } = options;
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    let opened = false;
    const failTimer = window.setTimeout(() => {
      ws.close();
      if (!opened) reject(new Error("socket timeout"));
    }, 5000);

    ws.onopen = () => {
      opened = true;
      window.clearTimeout(failTimer);
      ws.send(JSON.stringify(sessionStart(sessionId, deskId, preferredLanguage)));
      onState("open");
      resolve({
        sendPcm(pcm: Int16Array) {
          if (ws.readyState !== WebSocket.OPEN) return;
          ws.send(pcm.slice());
        },
        sendInterrupt() {
          if (ws.readyState !== WebSocket.OPEN) return;
          ws.send(JSON.stringify(clientInterrupt(sessionId)));
        },
        close() {
          ws.close();
        },
      });
    };

    ws.onmessage = (event: MessageEvent) => {
      if (typeof event.data === "string") {
        const parsed = parseServerEvent(event.data);
        if (parsed && parsed.session_id === sessionId) onEvent(parsed);
        return;
      }
      if (event.data instanceof ArrayBuffer) onPcm(event.data);
    };

    ws.onerror = () => {
      window.clearTimeout(failTimer);
      onState("error");
      if (!opened) reject(new Error("socket error"));
    };

    ws.onclose = () => {
      window.clearTimeout(failTimer);
      onState("closed");
      if (!opened) reject(new Error("socket closed"));
    };
  });
}
