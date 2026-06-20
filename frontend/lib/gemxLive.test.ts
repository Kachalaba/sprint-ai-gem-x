import { afterEach, describe, expect, it, vi } from "vitest";

import { openGemXLiveStream } from "./gemxLive";

class FakeSocket {
  static instances: FakeSocket[] = [];
  static OPEN = 1;
  readyState = FakeSocket.OPEN;
  sent: unknown[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }

  send(value: unknown) {
    this.sent.push(value);
  }

  close() {
    this.readyState = 3;
    this.onclose?.();
  }
}

describe("openGemXLiveStream", () => {
  afterEach(() => {
    FakeSocket.instances = [];
    vi.unstubAllGlobals();
  });

  it("keeps one frame in flight and replaces pending work with the newest frame", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    const updates = vi.fn();
    const stream = openGemXLiveStream("session-1", updates, vi.fn());
    const socket = FakeSocket.instances[0];
    socket.onopen?.();

    stream.sendFrame(new Blob(["first"]));
    stream.sendFrame(new Blob(["old-pending"]));
    stream.sendFrame(new Blob(["newest"]));
    await vi.waitFor(() => expect(socket.sent).toHaveLength(1));

    socket.onmessage?.(
      new MessageEvent("message", {
        data: JSON.stringify({ session_id: "session-1", sequence: 1 }),
      }),
    );

    await vi.waitFor(() => expect(socket.sent).toHaveLength(2));
    expect(updates).toHaveBeenCalledOnce();
  });

  it("sends calibration control and closes deterministically", () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    const stream = openGemXLiveStream("session-1", vi.fn(), vi.fn());
    const socket = FakeSocket.instances[0];
    socket.onopen?.();

    stream.calibrate();
    stream.close();

    expect(socket.sent[0]).toBe(JSON.stringify({ type: "calibrate" }));
    expect(socket.sent[1]).toBe(JSON.stringify({ type: "close" }));
    expect(socket.readyState).toBe(3);
  });
});
