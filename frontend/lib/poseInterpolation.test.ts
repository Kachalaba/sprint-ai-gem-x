import { describe, expect, it } from "vitest";

import { samplePose, type TimedLandmarks } from "./poseInterpolation";

describe("samplePose", () => {
  it("interpolates matching landmarks at the requested render time", () => {
    const previous: TimedLandmarks = {
      at: 100,
      landmarks: { left_shoulder: { x: 0.2, y: 0.4 } },
    };
    const current: TimedLandmarks = {
      at: 200,
      landmarks: { left_shoulder: { x: 0.6, y: 0.8 } },
    };

    const sampled = samplePose(previous, current, 150);
    expect(sampled.left_shoulder.x).toBeCloseTo(0.4);
    expect(sampled.left_shoulder.y).toBeCloseTo(0.6);
  });

  it("expires stale poses instead of freezing the skeleton", () => {
    const current: TimedLandmarks = {
      at: 100,
      landmarks: { left_shoulder: { x: 0.2, y: 0.4 } },
    };

    expect(samplePose(null, current, 701, 600)).toEqual({});
  });

  it("predicts a fresh pose slightly forward to compensate inference latency", () => {
    const previous: TimedLandmarks = {
      at: 100,
      landmarks: { left_wrist: { x: 0.2, y: 0.3 } },
    };
    const current: TimedLandmarks = {
      at: 200,
      landmarks: { left_wrist: { x: 0.4, y: 0.5 } },
    };

    const sampled = samplePose(previous, current, 250);

    expect(sampled.left_wrist.x).toBeCloseTo(0.5);
    expect(sampled.left_wrist.y).toBeCloseTo(0.6);
  });
});
