import type { LiveRehabUpdate } from "./rehabilitation";

const BACKEND_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

export type GemXLiveStream = {
  sendFrame: (frame: Blob) => void;
  calibrate: () => void;
  close: () => void;
};

function websocketUrl(sessionId: string) {
  const url = new URL(
    `/api/analysis/rehabilitation/live/${sessionId}/stream`,
    BACKEND_URL,
  );
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

export function openGemXLiveStream(
  sessionId: string,
  onUpdate: (update: LiveRehabUpdate) => void,
  onError: () => void,
  onOpen?: () => void,
): GemXLiveStream {
  const socket = new WebSocket(websocketUrl(sessionId));
  let inFlight = false;
  let pending: Blob | null = null;
  let closed = false;

  const sendNow = async (frame: Blob) => {
    if (closed || socket.readyState !== WebSocket.OPEN) return;
    inFlight = true;
    try {
      const payload = await frame.arrayBuffer();
      if (!closed && socket.readyState === WebSocket.OPEN) socket.send(payload);
      else inFlight = false;
    } catch {
      inFlight = false;
      onError();
    }
  };

  const flushPending = () => {
    const next = pending;
    pending = null;
    if (next) void sendNow(next);
  };

  socket.onopen = () => onOpen?.();
  socket.onerror = () => onError();
  socket.onmessage = (event) => {
    let payload: LiveRehabUpdate | { type?: string };
    try {
      payload = JSON.parse(String(event.data)) as LiveRehabUpdate | { type?: string };
    } catch {
      onError();
      return;
    }
    inFlight = false;
    if ("session_id" in payload) onUpdate(payload);
    else if (payload.type === "error") onError();
    flushPending();
  };

  return {
    sendFrame(frame) {
      if (closed || socket.readyState !== WebSocket.OPEN) return;
      if (inFlight) {
        pending = frame;
        return;
      }
      void sendNow(frame);
    },
    calibrate() {
      if (!closed && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "calibrate" }));
      }
    },
    close() {
      if (closed) return;
      closed = true;
      pending = null;
      if (socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "close" }));
      }
      socket.close();
    },
  };
}
