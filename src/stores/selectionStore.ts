import { create } from 'zustand';

export type SelectedEntityType = 'train' | 'station' | 'disruption' | 'route' | null;

interface SelectionState {
  selectedType: SelectedEntityType;
  selectedId: string | null;
  source?: string | null;
  selectEntity: (type: SelectedEntityType, id: string, source?: string) => void;
  clearSelection: () => void;
}

export const useSelectionStore = create<SelectionState>((set) => ({
  selectedType: null,
  selectedId: null,
  source: null,
  selectEntity: (type, id, source) => set({
    selectedType: type,
    selectedId: id,
    source: source ?? null,
  }),
  clearSelection: () => set({
    selectedType: null,
    selectedId: null,
    source: null,
  }),
}));
