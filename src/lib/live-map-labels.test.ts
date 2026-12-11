import { describe, expect, it } from "vitest";
import { buildLiveMapCountLabel, liveTrainHeadline, shouldShowLiveTrainLabel } from "./live-map-labels";

describe("buildLiveMapCountLabel", () => {
  it("keeps raw/positionless backlog out of the user-facing live train label", () => {
    expect(buildLiveMapCountLabel({
      showTrains: true,
      visibleTrainCount: 0,
      activeTrainCount: 0,
      positionBacklogCount: 12000,
      positionBacklogLabel: "ritten zonder bruikbare coordinaten",
    })).toBe("0 actieve treinen");
  });

  it("does not expose diagnostic active-record totals as visible trains", () => {
    expect(buildLiveMapCountLabel({
      showTrains: true,
      visibleTrainCount: 3,
      activeTrainCount: 8,
    })).toBe("3 actieve treinen op kaart");
  });

  it("uses only visible count when visible and active are equal", () => {
    expect(buildLiveMapCountLabel({
      showTrains: true,
      visibleTrainCount: 5,
      activeTrainCount: 5,
    })).toBe("5 actieve treinen");
  });
});

describe("shouldShowLiveTrainLabel", () => {
  it("keeps labels hidden for ordinary live markers", () => {
    expect(shouldShowLiveTrainLabel({ isSelected: false, isFocused: false })).toBe(false);
  });

  it("shows a label only for an intentional selection or focus", () => {
    expect(shouldShowLiveTrainLabel({ isSelected: true, isFocused: false })).toBe(true);
    expect(shouldShowLiveTrainLabel({ isSelected: false, isFocused: true })).toBe(true);
  });
});

describe('liveTrainHeadline', () => {
  it('herhaalt het treintype niet als de titel het al bevat', () => {
    expect(liveTrainHeadline('IC', 'IC404')).toBe('IC 404');
    expect(liveTrainHeadline('ic', 'IC 404')).toBe('IC 404');
    expect(liveTrainHeadline('S', 'S83976')).toBe('S 83976');
  });

  it('voegt het type toe aan een kaal nummer en strip BE.NMBS.', () => {
    expect(liveTrainHeadline('IC', '404')).toBe('IC 404');
    expect(liveTrainHeadline('L', 'BE.NMBS.L1234')).toBe('L 1234');
    expect(liveTrainHeadline('', '404')).toBe('404');
  });
});
