import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell, BellRing } from 'lucide-react';

import { useUserNotifications } from '@/api/hooks';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { tr } from '@/lib/phrases';
import { cn } from '@/lib/utils';
import { trainSharePath } from '@/lib/share';
import { loadReadIds, saveReadIds, unreadNotifications, unwrapNotifications } from './notificationState';

const storage = () => {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
};

/**
 * Belletje voor live vertragingen op favoriete trajecten en treinen.
 * Alleen zichtbaar voor ingelogde gebruikers (favorieten zijn per account).
 */
export function NotificationBell() {
  const navigate = useNavigate();
  const { data } = useUserNotifications();
  const [readIds, setReadIds] = useState(() => loadReadIds(storage()));

  const items = useMemo(() => unwrapNotifications(data), [data]);
  const unread = useMemo(() => unreadNotifications(items, readIds), [items, readIds]);
  const watching = (data as UnsafeBackendPayload)?.watching || {};
  const watchingCount = Number(watching.routes || 0) + Number(watching.trains || 0);

  const markRead = (ids: string[]) => {
    const next = new Set(readIds);
    ids.forEach((id) => next.add(id));
    setReadIds(next);
    saveReadIds(storage(), next);
  };

  const label = unread.length > 0
    ? `${unread.length} ${tr('nieuwe meldingen voor je favorieten')}`
    : tr('Meldingen voor je favorieten');

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="spoor-mobile-tap relative h-10 w-10 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 sm:h-8 sm:w-8 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
          aria-label={label}
          data-notification-bell
        >
          {unread.length > 0 ? <BellRing size={18} /> : <Bell size={18} />}
          {unread.length > 0 && (
            <span className="absolute -top-0.5 -right-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-amber-500 px-1 text-[9px] font-bold text-white">
              {unread.length > 99 ? '99+' : unread.length}
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="spoor-notification-tray w-[min(24rem,calc(100vw-1rem))] p-0">
        <DropdownMenuLabel className="flex items-center justify-between border-b border-slate-100 px-3 py-3 dark:border-slate-800">
          <span>{tr('Je favorieten')}</span>
          {unread.length > 0 && (
            <button type="button" onClick={() => markRead(unread.map((i) => i.id))}
              className="rounded-full px-2 py-0.5 text-[10px] font-black uppercase text-blue-600 hover:bg-blue-50 dark:text-blue-300 dark:hover:bg-blue-900/30">
              {tr('Alles gelezen')}
            </button>
          )}
        </DropdownMenuLabel>
        {items.length > 0 ? items.slice(0, 8).map((item) => {
          const isUnread = !readIds.has(item.id);
          return (
            <DropdownMenuItem
              key={item.id}
              onClick={() => {
                markRead([item.id]);
                if (item.train_id) navigate(trainSharePath(item.train_id));
              }}
              className={cn('block cursor-pointer border-b border-slate-100 px-3 py-3 last:border-0 dark:border-slate-800', !isUnread && 'opacity-60')}
            >
              <p className="flex items-center gap-2 text-sm font-black text-slate-900 dark:text-white">
                <span className={cn('h-2 w-2 shrink-0 rounded-full', item.level === 'critical' ? 'bg-rose-500' : 'bg-amber-500')} aria-hidden="true" />
                <span className="line-clamp-1">{item.title}</span>
              </p>
              <p className="mt-1 line-clamp-2 pl-4 text-xs leading-relaxed text-slate-500 dark:text-slate-400">{item.body}</p>
            </DropdownMenuItem>
          );
        }) : (
          <div className="px-4 py-6 text-center text-sm font-semibold text-slate-500">
            {watchingCount > 0
              ? tr('Geen vertragingen op je favorieten in de komende twee uur.')
              : tr('Voeg een favoriet traject toe om hier vertragingen te zien.')}
          </div>
        )}
        <DropdownMenuSeparator className="m-0" />
        <DropdownMenuItem onClick={() => navigate('/personal')} className="cursor-pointer justify-center py-3 text-xs font-black uppercase tracking-wider text-blue-600 dark:text-blue-300">
          {tr('Favorieten beheren')}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
