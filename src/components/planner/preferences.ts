export type PlannerFilters = {
  maxTransfers: number;
  trainTypes: string[];
  platformBuffer: number;
  onlyDirect: boolean;
};

export const DEFAULT_FILTERS: PlannerFilters = {
  maxTransfers: 3,
  trainTypes: ["IC", "S", "L", "P", "INT"],
  platformBuffer: 0,
  onlyDirect: false,
};
