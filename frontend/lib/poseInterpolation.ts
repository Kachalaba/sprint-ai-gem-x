import type { NormalizedPoint } from "./rehabilitation";

export type TimedLandmarks = {
  at: number;
  landmarks: Record<string, NormalizedPoint>;
};

const clamp = (value: number, maximum: number) =>
  Math.max(0, Math.min(maximum, value));

export function samplePose(
  previous: TimedLandmarks | null,
  current: TimedLandmarks | null,
  renderAt: number,
  staleAfterMs = 600,
  maximumPredictionMs = 100,
): Record<string, NormalizedPoint> {
  if (!current || renderAt - current.at > staleAfterMs) return {};
  if (!previous || current.at <= previous.at) return current.landmarks;

  const sampleSpan = current.at - previous.at;
  const predictionRatio = Math.min(maximumPredictionMs / sampleSpan, 1);
  const alpha = clamp(
    (renderAt - previous.at) / sampleSpan,
    1 + predictionRatio,
  );
  const output: Record<string, NormalizedPoint> = {};
  for (const [name, point] of Object.entries(current.landmarks)) {
    const old = previous.landmarks[name];
    output[name] = old
      ? {
          x: old.x + (point.x - old.x) * alpha,
          y: old.y + (point.y - old.y) * alpha,
        }
      : point;
  }
  return output;
}
