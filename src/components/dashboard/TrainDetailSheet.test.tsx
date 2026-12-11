import { describe, expect, it } from "vitest";
import { estimateCurrentStopIndex, trainDetailName, trainReliabilityScore } from "./TrainDetailSheet";

describe("estimateCurrentStopIndex", () => {
  const stops = [
    { station: "Oostende" },
    { station: "Brugge" },
    { station: "Gent-Sint-Pieters" },
    { station: "Borgworm" },
    { station: "Ans" },
    { station: "Luik-Guillemins" },
  ];

  it("uses the clicked national-board station over stale origin-pinned live detail", () => {
    expect(estimateCurrentStopIndex(
      stops,
      { board_station: "Borgworm" },
      { current_stop: "Oostende", next_stop: "Oostende", left_count: 0 },
      {},
    )).toBe(3);
  });

  it("falls back from a next stop to the previous route stop when live detail is usable", () => {
    expect(estimateCurrentStopIndex(
      stops,
      {},
      { current_stop: "", next_stop: "Ans", left_count: 0 },
      {},
    )).toBe(3);
  });
});

describe("trainReliabilityScore", () => {
  it("ignores non-finite explicit reliability and uses the fallback score", () => {
    expect(trainReliabilityScore(Number.NaN, undefined, 96)).toBe(96);
    expect(trainReliabilityScore("NaN", 88, 96)).toBe(88);
  });

  it("clamps reliability scores to a percentage range", () => {
    expect(trainReliabilityScore(140, undefined, 96)).toBe(100);
    expect(trainReliabilityScore(undefined, -4, 96)).toBe(0);
  });
});


describe("trainDetailName", () => {
  it("preserves an observed board identity when the generic endpoint disagrees", () => {
    expect(trainDetailName("BE.NMBS.5571", { raw: { shortname: "L 5571", type: "L" } }, { train_type: "IC" })).toBe("L 5571");
  });

  it("uses the recorded service type on direct links and only the number when the type is unknown", () => {
    expect(trainDetailName("BE.NMBS.5571", {}, { train_type: "L", shortname: "BE.NMBS.5571" })).toBe("L 5571");
    expect(trainDetailName("BE.NMBS.5571", {}, {})).toBe("5571");
  });
});
