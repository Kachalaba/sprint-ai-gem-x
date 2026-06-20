import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  saveLiveRehabSession,
  type LiveRehabUpdate,
} from "@/lib/rehabilitation";
import { openGemXLiveStream } from "@/lib/gemxLive";

import { LiveRehabWorkspace } from "./LiveRehabWorkspace";

const getUserMedia = vi.fn();
let nextStreamUpdate: LiveRehabUpdate | null = null;
const report = {
  protocol: "shoulder_flexion" as const,
  total_correct_reps: 2,
  completion_score: 86,
  target_metrics: {
    left: { rom: 154 },
    right: { rom: 136 },
  },
  symmetry: { asymmetry_index: 12, score: 88 },
};

vi.mock("@/lib/rehabilitation", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/rehabilitation")>();
  return {
    ...original,
    createLiveRehabSession: vi.fn().mockResolvedValue({
      sessionId: "session-1",
      analysisFps: 5,
    }),
    deleteLiveRehabSession: vi.fn().mockResolvedValue(undefined),
    saveLiveRehabSession: vi.fn().mockResolvedValue({ sessionId: 91 }),
  };
});

vi.mock("@/lib/gemxLive", () => ({
  openGemXLiveStream: vi.fn(),
}));

describe("LiveRehabWorkspace", () => {
  beforeEach(() => {
    getUserMedia.mockReset();
    getUserMedia.mockResolvedValue({
      getTracks: () => [{ stop: vi.fn() }],
    });
    Object.defineProperty(HTMLElement.prototype, "requestFullscreen", {
      configurable: true,
      value: undefined,
    });
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia },
    });
    Object.defineProperty(HTMLMediaElement.prototype, "readyState", {
      configurable: true,
      get: () => 2,
    });
    Object.defineProperty(HTMLCanvasElement.prototype, "getContext", {
      configurable: true,
      value: () => ({ drawImage: vi.fn() }),
    });
    Object.defineProperty(HTMLCanvasElement.prototype, "toBlob", {
      configurable: true,
      value: (callback: BlobCallback) =>
        callback(new Blob(["frame"], { type: "image/jpeg" })),
    });
    nextStreamUpdate = null;
    vi.mocked(openGemXLiveStream).mockReset();
    vi.mocked(openGemXLiveStream).mockImplementation(
      (_sessionId, onUpdate, _onError, onOpen) => {
        window.queueMicrotask(() => onOpen?.());
        return {
          sendFrame: () => {
            if (nextStreamUpdate) onUpdate(nextStreamUpdate);
          },
          calibrate: vi.fn(),
          close: vi.fn(),
        };
      },
    );
    vi.mocked(saveLiveRehabSession).mockClear();
  });

  it("toggles the postural map without reacquiring the camera", async () => {
    const user = userEvent.setup();
    render(<LiveRehabWorkspace protocol="shoulder_flexion" />);

    await user.click(screen.getByRole("button", { name: "Запустити камеру" }));
    await user.click(
      screen.getByRole("switch", { name: "Показувати постуральну карту" }),
    );

    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(
      screen.getByRole("switch", { name: "Показувати постуральну карту" }),
    ).toHaveAttribute("aria-checked", "false");
  });

  it("requests fullscreen for the complete workspace", async () => {
    const user = userEvent.setup();
    const requestFullscreen = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(HTMLElement.prototype, "requestFullscreen", {
      configurable: true,
      value: requestFullscreen,
    });
    render(<LiveRehabWorkspace protocol="shoulder_flexion" />);

    await user.click(screen.getByRole("button", { name: "На весь екран" }));

    expect(requestFullscreen).toHaveBeenCalledTimes(1);
  });

  it("falls back to an app-level fullscreen surface and exits with Escape", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <LiveRehabWorkspace protocol="shoulder_flexion" />,
    );

    await user.click(screen.getByRole("button", { name: "На весь екран" }));

    expect(container.firstElementChild).toHaveClass("fixed", "inset-0");
    expect(
      screen.getByRole("button", { name: "Вийти з повноекранного режиму" }),
    ).toBeInTheDocument();

    await user.keyboard("{Escape}");

    expect(container.firstElementChild).not.toHaveClass("fixed");
  });

  it("emits completed analysis data with available camera confidence", async () => {
    const user = userEvent.setup();
    const onAnalysisChange = vi.fn();
    nextStreamUpdate = {
      session_id: "session-1",
      sequence: 1,
      pose_detected: true,
      landmarks: {},
      posture: { available: false },
      camera_level: {
        angle_deg: 0,
        confidence: 0.92,
        status: "level",
        relative: true,
      },
      report,
    };
    render(
      <LiveRehabWorkspace
        protocol="shoulder_flexion"
        onAnalysisChange={onAnalysisChange}
      />,
    );

    expect(onAnalysisChange).toHaveBeenCalledWith(null);
    await user.click(screen.getByRole("button", { name: "Запустити камеру" }));

    await waitFor(
      () =>
        expect(onAnalysisChange).toHaveBeenLastCalledWith({
          report,
          confidence: 0.92,
          poseCoverage: null,
        }),
      { timeout: 1500 },
    );
  });

  it("saves to the explicit athlete and emits live and persistence events", async () => {
    const user = userEvent.setup();
    const onLiveUpdate = vi.fn();
    const onSessionSaved = vi.fn();
    const update = {
      session_id: "session-1",
      sequence: 1,
      pose_detected: true,
      landmarks: {
        left_shoulder: { x: 0.4, y: 0.3 },
      },
      posture: { available: false },
      camera_level: {
        angle_deg: 0,
        confidence: 0.92,
        status: "level" as const,
        relative: true,
      },
      report,
    };
    nextStreamUpdate = update;

    render(
      <LiveRehabWorkspace
        protocol="shoulder_flexion"
        saveTarget={{ athleteId: 7, athleteName: "Patient A" }}
        onLiveUpdate={onLiveUpdate}
        onSessionSaved={onSessionSaved}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Запустити камеру" }));
    await waitFor(() => expect(onLiveUpdate).toHaveBeenLastCalledWith(update), {
      timeout: 1500,
    });
    await user.click(screen.getByRole("button", { name: "Зберегти" }));

    await waitFor(() =>
      expect(saveLiveRehabSession).toHaveBeenCalledWith("session-1", {
        athleteId: 7,
        athleteName: "Patient A",
      }),
    );
    expect(onSessionSaved).toHaveBeenCalledOnce();
    expect(onSessionSaved).toHaveBeenCalledWith(91);
  });
});
