import { describe, expect, it } from 'vitest';
import { loadReadIds, READ_KEY, saveReadIds, unreadNotifications, unwrapNotifications } from './notificationState';

const memory = () => {
  const data: Record<string, string> = {};
  return { getItem: (k: string) => data[k] ?? null, setItem: (k: string, v: string) => { data[k] = v; }, data };
};

describe('notificationState', () => {
  it('onthoudt gelezen meldingen en filtert ze uit', () => {
    const store = memory();
    saveReadIds(store, new Set(['a']));
    const read = loadReadIds(store);
    const items = unwrapNotifications({ items: [{ id: 'a' }, { id: 'b' }, { nope: 1 }] });
    expect(items.map((i) => i.id)).toEqual(['a', 'b']);
    expect(unreadNotifications(items, read).map((i) => i.id)).toEqual(['b']);
  });

  it('overleeft kapotte of geblokkeerde opslag', () => {
    expect(loadReadIds({ getItem: () => '{kapot' }).size).toBe(0);
    expect(loadReadIds(null).size).toBe(0);
    expect(() => saveReadIds({ setItem: () => { throw new Error('quota'); } }, new Set(['x']))).not.toThrow();
  });

  it('bewaart hoogstens 200 ids', () => {
    const store = memory();
    saveReadIds(store, new Set(Array.from({ length: 250 }, (_, i) => `id${i}`)));
    expect(JSON.parse(store.data[READ_KEY])).toHaveLength(200);
  });
});
