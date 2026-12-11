"use client";

import React, { useMemo, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import LiveMap from '@/components/dashboard/LiveMap';
import { useReplayPersistedRealtimeSnapshot, useRealtimePersistedSnapshots } from '@/api/hooks';
import { cn } from '@/lib/utils';
import { normalizeDelayFromSource } from '@/lib/normalize';
import { AlertTriangle, Clock, Loader2, Map, RefreshCw, TrainFront } from 'lucide-react';
import { tr } from "@/lib/phrases";

function unwrapList(value: UnsafeBackendPayload): UnsafeBackendPayload[] {
  if (Array.isArray(value)) return value;
  if (Array.isArray(value?.snapshots)) return value.snapshots;
  if (Array.isArray(value?.rows)) return value.rows;
  if (Array.isArray(value?.data)) return value.data;
  return [];
}

function replayItems(snapshot: UnsafeBackendPayload): UnsafeBackendPayload[] {
  if (Array.isArray(snapshot?.features)) return snapshot.features;
  if (Array.isArray(snapshot?.trains)) return snapshot.trains;
  if (Array.isArray(snapshot?.vehicles)) return snapshot.vehicles;
  if (Array.isArray(snapshot?.rows)) return snapshot.rows;
  if (Array.isArray(snapshot?.data)) return snapshot.data;
  return [];
}

function trainDelayMinutes(item: UnsafeBackendPayload): number {
  const source = item?.properties ?? item ?? {};
  return normalizeDelayFromSource(source, [
    ['delay_minutes', 'minutes'],
    ['delayMinutes', 'minutes'],
    ['delay_min', 'minutes'],
    ['current_delay_min', 'minutes'],
    ['delay_seconds', 'seconds'],
    ['delay_sec', 'seconds'],
    ['delay'],
  ]);
}

function trainLabel(item: UnsafeBackendPayload): string {
  const source = item?.properties ?? item ?? {};
  return String(source.shortname ?? source.train_no ?? source.trainNum ?? source.id ?? source.vehicle ?? tr('Trein')).replace('BE.NMBS.', '');
}

function trainDestination(item: UnsafeBackendPayload): string {
  const source = item?.properties ?? item ?? {};
  return String(source.destination ?? source.to ?? source.direction ?? source.next_stop ?? '').trim();
}

function formatSnapshotTime(value: UnsafeBackendPayload): string {
  const text = String(value ?? '').trim();
  return text ? text.slice(0, 19).replace('T', ' ') : 'n/a';
}

export default function SnapshotReplayPanel() {
  const [selectedSnapshotId, setSelectedSnapshotId] = useState<number | string | undefined>();
  const persistedSnapshotsQuery = useRealtimePersistedSnapshots(10);
  const replaySnapshotQuery = useReplayPersistedRealtimeSnapshot(selectedSnapshotId);
  const persistedSnapshots = unwrapList(persistedSnapshotsQuery.data);
  const replaySnapshot = (replaySnapshotQuery.data as UnsafeBackendPayload) ?? null;
  const items = useMemo(() => replayItems(replaySnapshot), [replaySnapshot]);
  const delayedItems = useMemo(
    () => items.filter(item => trainDelayMinutes(item) > 0).sort((a, b) => trainDelayMinutes(b) - trainDelayMinutes(a)),
    [items],
  );
  const selectedRecord = persistedSnapshots.find((item: UnsafeBackendPayload) => String(item.id) === String(selectedSnapshotId));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <Card className="border-none shadow-sm bg-white dark:bg-slate-900 rounded-2xl">
          <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
            <div className="flex items-center gap-2">
              <Clock size={20} className="text-indigo-500" />
              <CardTitle className="text-base font-bold">Snapshot replay</CardTitle>
            </div>
            {persistedSnapshotsQuery.isFetching && <Loader2 size={14} className="animate-spin text-slate-400" />}
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
              {persistedSnapshots.map((snapshot: UnsafeBackendPayload) => (
                <button
                  key={snapshot.id}
                  type="button"
                  disabled={snapshot.replayable === false}
                  onClick={() => setSelectedSnapshotId(snapshot.id)}
                  className={cn(
                    'w-full rounded-xl border px-3 py-2 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60',
                    snapshot.replayable === false
                      ? 'border-rose-100 bg-rose-50 dark:border-rose-900/40 dark:bg-rose-950/20'
                      : String(selectedSnapshotId) === String(snapshot.id)
                        ? 'border-indigo-300 bg-indigo-50 dark:border-indigo-700 dark:bg-indigo-950/30'
                        : 'border-slate-100 bg-slate-50 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-800 dark:hover:bg-slate-700',
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-800 dark:text-slate-100">#{snapshot.id}</span>
                    <Badge variant="outline" className="text-[9px]">
                      {snapshot.replayable === false ? 'niet replaybaar' : `${snapshot.count ?? 0} treinen`}
                    </Badge>
                  </div>
                  <p className="mt-1 text-[11px] font-mono text-slate-500">
                    {formatSnapshotTime(snapshot.recorded_at ?? snapshot.generated_at)}
                  </p>
                </button>
              ))}
              {!persistedSnapshots.length && (
                <p className="rounded-xl bg-slate-50 dark:bg-slate-800 px-3 py-2 text-xs text-slate-500">{tr("Nog geen persisted snapshots om te replayen.")}</p>
              )}
            </div>

            <Button
              variant="outline"
              size="sm"
              onClick={() => persistedSnapshotsQuery.refetch()}
              className="w-full rounded-xl gap-2 text-xs"
            >
              <RefreshCw size={12} />{tr("Snapshot index verversen")}</Button>
          </CardContent>
        </Card>

        <Card className="border-none shadow-sm bg-white dark:bg-slate-900 rounded-2xl xl:col-span-2">
          <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
            <div className="flex items-center gap-2">
              <Map size={20} className="text-indigo-500" />
              <CardTitle className="text-base font-bold">Replay preview</CardTitle>
            </div>
            {replaySnapshotQuery.isFetching && <Loader2 size={14} className="animate-spin text-slate-400" />}
          </CardHeader>
          <CardContent className="space-y-4">
            {selectedSnapshotId ? (
              <>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                  {[
                    { label: 'Snapshot', value: `#${selectedSnapshotId}` },
                    { label: tr('Treinen'), value: items.length },
                    { label: tr('Vertraagd'), value: delayedItems.length },
                    { label: 'Tijdstip', value: formatSnapshotTime(selectedRecord?.recorded_at ?? replaySnapshot?.generated_at) },
                  ].map(item => (
                    <div key={item.label} className="rounded-xl bg-slate-50 dark:bg-slate-800 p-3">
                      <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">{item.label}</p>
                      <p className="mt-1 text-sm font-black text-slate-800 dark:text-slate-100 truncate">{item.value}</p>
                    </div>
                  ))}
                </div>

                <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                  <div className="lg:col-span-2 h-[520px] min-h-[360px] overflow-hidden rounded-2xl">
                    <LiveMap
                      snapshotDataOverride={replaySnapshot}
                      disableRealtime
                      replayLabel={`replay #${selectedSnapshotId}`}
                      showDisruptions={false}
                    />
                  </div>

                  <div className="rounded-2xl border border-slate-100 dark:border-slate-800 p-3 space-y-3">
                    <div className="flex items-center gap-2">
                      <TrainFront size={16} className="text-rose-500" />
                      <p className="text-xs font-bold uppercase tracking-widest text-slate-400">{tr("Top vertragingen")}</p>
                    </div>
                    <div className="space-y-2 max-h-[430px] overflow-y-auto pr-1">
                      {delayedItems.slice(0, 8).map((item, index) => (
                        <div key={`${trainLabel(item)}-${index}`} className="rounded-xl bg-slate-50 dark:bg-slate-800 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-bold text-slate-800 dark:text-slate-100 truncate">{trainLabel(item)}</span>
                            <Badge className={cn('text-[9px]', trainDelayMinutes(item) >= 15 ? 'bg-rose-500' : 'bg-amber-500')}>
                              +{trainDelayMinutes(item)}m
                            </Badge>
                          </div>
                          {trainDestination(item) && (
                            <p className="mt-1 text-[11px] text-slate-500 truncate">{trainDestination(item)}</p>
                          )}
                        </div>
                      ))}
                      {!delayedItems.length && (
                        <p className="rounded-xl bg-emerald-50 dark:bg-emerald-900/20 px-3 py-2 text-xs text-emerald-700 dark:text-emerald-300">{tr("Geen vertraagde treinen in deze replay.")}</p>
                      )}
                    </div>
                  </div>
                </div>
              </>
            ) : (
              <div className="rounded-2xl border border-dashed border-slate-200 dark:border-slate-800 p-8 text-center">
                <AlertTriangle size={22} className="mx-auto text-slate-400" />
                <p className="mt-2 text-sm font-bold text-slate-700 dark:text-slate-200">{tr("Selecteer een snapshot")}</p>
                <p className="mt-1 text-xs text-slate-500">{tr("De historische kaartpreview en vertragingstoplijst verschijnen hier.")}</p>
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
