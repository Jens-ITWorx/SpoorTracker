/** Gelezen meldingen per browser (een gemak, geen gedeelde staat). */
export const READ_KEY = 'spoortracker-read-notifications';
const MAX_REMEMBERED = 200;

export type NotificationItem = {
  id: string;
  kind: 'route_delay' | 'train_delay';
  level: 'warning' | 'critical';
  title: string;
  body: string;
  train_id?: string;
};

export function loadReadIds(storage: Pick<Storage, 'getItem'> | null): Set<string> {
  try {
    const parsed = JSON.parse(storage?.getItem(READ_KEY) || '[]');
    return new Set(Array.isArray(parsed) ? parsed.filter((x) => typeof x === 'string') : []);
  } catch {
    return new Set();
  }
}

export function saveReadIds(storage: Pick<Storage, 'setItem'> | null, ids: Set<string>): void {
  try {
    storage?.setItem(READ_KEY, JSON.stringify([...ids].slice(-MAX_REMEMBERED)));
  } catch {
    // Opslag geblokkeerd (privévenster): gelezen-status blijft dan per sessie.
  }
}

export function unwrapNotifications(payload: unknown): NotificationItem[] {
  const items = (payload as { items?: unknown })?.items;
  return Array.isArray(items) ? (items.filter((i) => i && typeof (i as NotificationItem).id === 'string') as NotificationItem[]) : [];
}

export function unreadNotifications(items: NotificationItem[], readIds: Set<string>): NotificationItem[] {
  return items.filter((item) => !readIds.has(item.id));
}
