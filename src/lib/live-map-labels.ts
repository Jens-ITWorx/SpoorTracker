import { tr } from './phrases';
export type LiveMapCountLabelInput = {
  showTrains: boolean;
  visibleTrainCount: number;
  activeTrainCount: number;
  positionBacklogCount?: number;
  positionBacklogLabel?: string;
};

const cleanCount = (value: number) => (Number.isFinite(value) && value > 0 ? Math.floor(value) : 0);

export const shouldShowLiveTrainLabel = ({
  isSelected,
  isFocused,
}: {
  isSelected: boolean;
  isFocused: boolean;
}) => isSelected || isFocused;

export const buildLiveMapCountLabel = ({
  showTrains,
  visibleTrainCount,
  activeTrainCount,
}: LiveMapCountLabelInput): string => {
  if (!showTrains) return tr("Kaart");

  const visible = cleanCount(visibleTrainCount);
  const active = cleanCount(activeTrainCount);

  if (visible === 0) {
    return `0 ${tr("actieve treinen")}`;
  }

  if (active > visible) {
    return `${visible} ${tr("actieve treinen op kaart")}`;
  }

  return `${visible} ${tr("actieve treinen")}`;
};

/**
 * "IC 404" uit type + titel, zonder het type te herhalen als de titel het al
 * bevat ("IC404", "IC 404") en zonder de "BE.NMBS."-prefix.
 */
export const liveTrainHeadline = (type: unknown, title: unknown): string => {
  const kind = String(type || '').trim().toUpperCase();
  const name = String(title || '').trim().replace(/^BE\.NMBS\./i, '');
  if (!kind) return name || tr('Trein');
  if (!name) return kind;
  const compact = name.replace(/\s+/g, '').toUpperCase();
  if (compact.startsWith(kind)) {
    const rest = name.replace(/\s+/g, '').slice(kind.length);
    return rest ? `${kind} ${rest}` : kind;
  }
  return `${kind} ${name}`;
};
