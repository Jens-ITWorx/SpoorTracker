"use client";

import React, { useMemo, useState } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from '@/components/ui/alert-dialog';
import { Label } from '@/components/ui/label';
import { api } from '@/api/client';
import { useUserTrips, useAddUserTrip, useDeleteUserTrip, useAuth } from '@/api/hooks';
import { AlertCircle, CheckCircle2, Download, Loader2, Search, Plus, Trash2, TrainFront, MapPin, Clock, X } from 'lucide-react';
import { useTranslation } from '@/context/LanguageContext';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import TrainDetailSheet from '@/components/dashboard/TrainDetailSheet';
import { normalizeDelayFromSource, normalizeUserTrip, unwrapRows } from '@/lib/normalize';
import { AuthStatePanel, OperationalStatus } from '@/components/ui/OperationalStatus';
import { tr } from "@/lib/phrases";
import { ErrorState, LoadingWorkspace } from "@/components/platform/primitives";

const STATUS_LABELS: Record<string, string> = {
  planned: tr('Gepland'),
  active: tr('Actief'),
  completed: tr('Voltooid'),
  cancelled: tr('Geannuleerd'),
};

function tripDelayMinutes(row: UnsafeBackendPayload): number {
  return normalizeDelayFromSource(row);
}

function tripCompletenessLabel(row: UnsafeBackendPayload): string {
  const completeness = String(row.completeness || 'complete');
  if (completeness === 'minimal') return 'Minimale info';
  if (completeness === 'partial') return 'Onvolledig';
  return 'Compleet';
}

function tripCompletenessTone(row: UnsafeBackendPayload): string {
  const completeness = String(row.completeness || 'complete');
  if (completeness === 'minimal') return 'bg-rose-50 text-rose-700 dark:bg-rose-900/20 dark:text-rose-200';
  if (completeness === 'partial') return 'bg-amber-50 text-amber-700 dark:bg-amber-900/20 dark:text-amber-200';
  return 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-200';
}

function primaryMissingReason(row: UnsafeBackendPayload): string {
  const reasons = row.missing_reasons && typeof row.missing_reasons === 'object' ? row.missing_reasons as Record<string, string> : {};
  return reasons.route || reasons.origin || reasons.destination || reasons.timing || reasons.train_reference || '';
}

function canOpenTrain(row: UnsafeBackendPayload): boolean {
  return Boolean(row.can_open_train_detail && row.vehicle_id);
}

const Trips = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const authQuery = useAuth();
  const authData = authQuery.data;
  const isLoggedIn = !!(authData as UnsafeBackendPayload)?.authenticated;

  const [query, setQuery]           = useState('');
  const [filter, setFilter]         = useState('all');
  const [addOpen, setAddOpen]       = useState(false);
  const [selectedTrainId, setSelectedTrainId] = useState<string | null>(null);
  const [selectedTrip, setSelectedTrip] = useState<UnsafeBackendPayload | null>(null);
  const [showAll, setShowAll]       = useState(false);
  const [pendingDeleteTrip, setPendingDeleteTrip] = useState<number | null>(null);
  const [form, setForm]             = useState({
    origin_name: '', destination_name: '',
    trip_date: '', planned_departure: '',
    vehicle_id: '', train_type: '', notes: '',
  });

  const tripsQuery   = useUserTrips({ limit: 200, sort_by: 'date_desc' }, { enabled: isLoggedIn });
  const addTrip      = useAddUserTrip();
  const deleteTrip   = useDeleteUserTrip();

  const rows: UnsafeBackendPayload[] = useMemo(() => {
    return unwrapRows(tripsQuery.data, ['data', 'trips', 'items', 'rows']).map(normalizeUserTrip);
  }, [tripsQuery.data]);

  const filtered = useMemo(() => {
    let list = rows;
    if (filter !== 'all') list = list.filter((r: UnsafeBackendPayload) => (r.status || 'completed') === filter);
    if (query.trim()) {
      const q = query.toLowerCase();
      list = list.filter((r: UnsafeBackendPayload) =>
        [r.origin_name, r.destination_name, r.vehicle_id, r.train_number, r.train_type, r.trip_date]
          .join(' ').toLowerCase().includes(q)
      );
    }
    return list;
  }, [rows, query, filter]);
  const visibleRows = showAll ? filtered : filtered.slice(0, 30);
  const hiddenCount = Math.max(0, filtered.length - visibleRows.length);
  const hasActiveTripFilter = query.trim() !== '' || filter !== 'all';
  const canSubmitTrip = form.origin_name.trim() !== '' && form.destination_name.trim() !== '' && !addTrip.isPending;

  const handleAdd = async () => {
    if (!form.origin_name.trim() || !form.destination_name.trim()) {
      toast.error('Vul minimaal herkomst en bestemming in.');
      return;
    }
    try {
      await addTrip.mutateAsync({
        ...form,
        origin_name: form.origin_name.trim(),
        destination_name: form.destination_name.trim(),
        vehicle_id: form.vehicle_id.trim(),
        train_type: form.train_type.trim().toUpperCase(),
        notes: form.notes.trim(),
        status: 'planned',
        source: 'manual',
      });
      toast.success(tr('Rit toegevoegd.'));
      setAddOpen(false);
      setForm({ origin_name: '', destination_name: '', trip_date: '', planned_departure: '', vehicle_id: '', train_type: '', notes: '' });
    } catch {
      toast.error(tr('Kon rit niet opslaan.'));
    }
  };

  const confirmDelete = async () => {
    if (pendingDeleteTrip === null) return;
    try {
      await deleteTrip.mutateAsync(pendingDeleteTrip);
      toast.success(tr('Rit verwijderd.'));
      setPendingDeleteTrip(null);
    } catch {
      toast.error(tr('Kon rit niet verwijderen.'));
    }
  };

  const handleDelete = (tripId: number) => {
    setPendingDeleteTrip(tripId);
  };

  if (authQuery.isLoading) {
    return (
      <div className="spoor-page">
        <div className="spoor-page-inner">
          <AuthStatePanel loading authenticated={false} onSignIn={() => navigate('/settings')} />
        </div>
      </div>
    );
  }

  if (!isLoggedIn) {
    return (
      <div className="spoor-page">
        <div className="spoor-page-inner">
          <AuthStatePanel loading={false} authenticated={false} onSignIn={() => navigate('/settings')} />
        </div>
      </div>
    );
  }

  return (
    <div className="spoor-page">
      <div className="spoor-page-inner spoor-page-stack">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <div>
            <h1 className="spoor-page-title">{tr("Mijn Ritten")}</h1>
            <p className="text-slate-500 mt-1">{tr("Persoonlijke reishistoriek — handmatig bijgehouden of automatisch via de planner.")}</p>
          </div>
          <div className="flex w-full items-center gap-2 sm:w-auto">
            <a
              href={api.trips.exportCsv()}
              className="inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-xl border border-slate-200 px-3 text-sm font-bold transition-colors hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800 sm:h-9 sm:flex-none"
            >
              <Download size={16} /> Export
            </a>
            <Button
              onClick={() => setAddOpen(true)}
              className="h-10 flex-1 rounded-xl bg-blue-600 px-3 font-bold text-white hover:bg-blue-700 sm:h-9 sm:flex-none"
            >
              <Plus size={16} />{tr("Rit toevoegen")}</Button>
          </div>
        </div>

        {/* Stats strip */}
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          {[
            { label: tr('Totaal'),       val: rows.length,                                                          color: 'text-blue-600',    bg: 'bg-blue-50 dark:bg-blue-900/20' },
            { label: tr('Gepland'),      val: rows.filter((r:UnsafeBackendPayload) => r.status === 'planned').length,               color: 'text-slate-600',   bg: 'bg-slate-50 dark:bg-slate-800' },
            { label: tr('Voltooid'),     val: rows.filter((r:UnsafeBackendPayload) => r.status === 'completed' || !r.status).length, color: 'text-emerald-600', bg: 'bg-emerald-50 dark:bg-emerald-900/20' },
            { label: 'Onvolledig',    val: rows.filter((r:UnsafeBackendPayload) => r.completeness !== 'complete').length,          color: 'text-rose-600',    bg: 'bg-rose-50 dark:bg-rose-900/20' },
          ].map(k => (
            <div key={k.label} className={cn('rounded-lg border border-slate-100/70 p-2.5 dark:border-slate-800/70', k.bg)}>
              <p className="text-[10px] font-bold uppercase tracking-widest text-slate-500 mb-1">{k.label}</p>
              <p className={cn('text-lg font-black', k.color)}>{k.val}</p>
            </div>
          ))}
        </div>

        {/* Filter + search */}
        <div className="spoor-surface">
          <div className="grid gap-2 border-b border-slate-100 p-3 dark:border-slate-800 sm:flex sm:flex-wrap">
            <div className="relative min-w-0 flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={14} />
              <Input className="h-11 rounded-xl border-none bg-surface-muted pl-9 pr-10" aria-label={tr("Zoek rit...")} placeholder={tr("Zoek rit...")} value={query} onChange={e => { setQuery(e.target.value); setShowAll(false); }} />
              {query && (
                <button
                  type="button"
                  onClick={() => { setQuery(''); setShowAll(false); }}
                  className="absolute right-2 top-1/2 inline-flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-200 hover:text-slate-700 dark:hover:bg-slate-700 dark:hover:text-white"
                  aria-label={tr("Zoekterm wissen")}
                >
                  <X size={14} />
                </button>
              )}
            </div>
            <Select value={filter} onValueChange={(value) => { setFilter(value); setShowAll(false); }}>
              <SelectTrigger aria-label={tr("Ritstatus")} className="h-11 w-full rounded-xl sm:w-40"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tr("Alle ritten")}</SelectItem>
                <SelectItem value="planned">{tr("Gepland")}</SelectItem>
                <SelectItem value="active">{tr("Actief")}</SelectItem>
                <SelectItem value="completed">{tr("Voltooid")}</SelectItem>
                <SelectItem value="cancelled">{tr("Geannuleerd")}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {tripsQuery.isLoading ? (
            <LoadingWorkspace title={tr("Ritten laden...")}
              description={tr("Je filters en tabel blijven op hun plaats terwijl de persoonlijke ritten worden opgehaald.")} />
          ) : tripsQuery.isError ? (
            <ErrorState
              className="m-4"
              title={tr("Ritten konden niet worden geladen.")}
              description={tr("Controleer je sessie of probeer opnieuw.")}
              retry={() => tripsQuery.refetch()}
            />
          ) : filtered.length === 0 ? (
            <div className="spoor-empty-workspace">
              <OperationalStatus
                tone={hasActiveTripFilter ? 'warning' : 'info'}
                icon={TrainFront}
                title={hasActiveTripFilter ? tr('Geen ritten met deze filters') : tr('Maak van je eerste traject een persoonlijke rit')}
                description={hasActiveTripFilter ? tr('Pas je zoekopdracht aan of wis de filters om alle ritten opnieuw te tonen.') : tr('Voeg een rit handmatig toe of bewaar een verbinding vanuit de routeplanner.')}
                actions={hasActiveTripFilter
                  ? [{ label: tr('Filters wissen'), onClick: () => { setQuery(''); setFilter('all'); setShowAll(false); } }]
                  : [{ label: tr('Plan een rit'), onClick: () => navigate('/planner') }, { label: tr('Rit toevoegen'), onClick: () => setAddOpen(true), variant: 'outline' }]}
                className="w-full max-w-xl"
              />
            </div>
          ) : (
            <div className="divide-y divide-slate-50 dark:divide-slate-800">
              {visibleRows.map((row: UnsafeBackendPayload) => {
                const delay = tripDelayMinutes(row);
                const status = row.status || 'completed';
                const missingReason = primaryMissingReason(row);
                const openTrain = canOpenTrain(row);
                return (
                  <div
                    key={row.trip_id}
                    role="button"
                    tabIndex={0}
                    aria-label={`Open ritdetails voor ${row.route_label || tr('onvolledige rit')}`}
                    onClick={() => setSelectedTrip(row)}
                    onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelectedTrip(row); } }}
                    className="group flex cursor-pointer flex-col gap-3 px-3 py-3 transition-colors hover:bg-slate-50 focus:bg-slate-50 focus:outline-none dark:hover:bg-slate-800/30 dark:focus:bg-slate-800/30 sm:flex-row sm:items-center sm:px-4 sm:py-2.5"
                  >
                    <div className="flex min-w-0 items-start gap-3 sm:flex-1">
                      <div className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg', row.completeness === 'complete' ? 'bg-slate-100 dark:bg-slate-800' : 'bg-amber-50 dark:bg-amber-900/20')}>
                        {row.completeness === 'complete' ? <CheckCircle2 className="text-emerald-500" size={16} /> : <AlertCircle className="text-amber-500" size={16} />}
                      </div>
                      <div className="min-w-0 flex-1">
                      <div className="mb-1 flex min-w-0 flex-wrap items-center gap-1.5 sm:gap-2">
                        <p className="font-bold text-slate-900 dark:text-white truncate">
                          {row.route_label || tr('Onvolledige rit')}
                        </p>
                        <Badge className={cn('text-[9px] font-bold border-none',
                          status === 'planned' ? 'bg-blue-100 text-blue-700' :
                          status === 'active'  ? 'bg-emerald-100 text-emerald-700' :
                          status === 'cancelled' ? 'bg-rose-100 text-rose-700' :
                          'bg-slate-100 text-slate-600'
                        )}>
                          {row.status_label || STATUS_LABELS[status] || status}
                        </Badge>
                        {row.completeness !== 'complete' && (
                          <Badge className={cn('border-none text-[9px] font-bold', tripCompletenessTone(row))}>
                            {tripCompletenessLabel(row)}
                          </Badge>
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-400">
                        {row.trip_date && <span className="flex items-center gap-1"><Clock size={11} />{row.trip_date}</span>}
                        {row.departure_display && <span>{row.departure_display}</span>}
                        {(row.train_type || row.train_label) && <span>{row.train_type || tr('Trein')} {row.train_label && row.train_label !== 'Geen trein gekoppeld' ? row.train_label : ''}</span>}
                        {missingReason && <span className="text-amber-600 dark:text-amber-300">{missingReason}</span>}
                      </div>
                      </div>
                    </div>
                    <div className="flex w-full shrink-0 items-center justify-end gap-2 sm:w-auto sm:gap-3">
                      {delay > 0 && (
                        <Badge className="bg-amber-500/10 text-amber-600 border-none font-bold text-[10px]">+{delay}m</Badge>
                      )}
                      {openTrain && (
                        <Button type="button" variant="ghost" size="icon" className="h-11 w-11 rounded-xl opacity-100 transition-opacity md:h-8 md:w-8 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
                          aria-label={`Toon trein ${row.vehicle_id} op kaart`} onClick={(event) => { event.stopPropagation(); setSelectedTrainId(row.vehicle_id); }}>
                          <MapPin size={14} className="text-blue-500" />
                        </Button>
                      )}
                      <Button type="button" variant="ghost" size="icon" className="h-11 w-11 rounded-xl text-rose-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-900/20 opacity-100 transition-opacity md:h-8 md:w-8 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100"
                        aria-label={`Verwijder rit ${row.route_label || row.trip_id}`} onClick={(event) => { event.stopPropagation(); handleDelete(row.trip_id); }}>
                        <Trash2 size={14} />
                      </Button>
                    </div>
                  </div>
                );
              })}
              {hiddenCount > 0 && (
                <div className="flex justify-center border-t border-slate-100 p-3 dark:border-slate-800">
                  <Button variant="outline" onClick={() => setShowAll(true)} className="h-11 w-full rounded-xl px-3 text-sm font-black sm:h-8 sm:w-auto sm:rounded-full sm:text-xs">
                    Toon {hiddenCount} extra ritten
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Add trip dialog */}
      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent className="max-h-[calc(100dvh-1rem)] overflow-y-auto rounded-xl sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="text-xl font-black">{tr("Rit toevoegen")}</DialogTitle>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">Herkomst *</Label>
                <Input placeholder="Bijv. Gent-Sint-Pieters" value={form.origin_name}
                  onChange={e => setForm(f => ({...f, origin_name: e.target.value}))} className="rounded-xl" />
              </div>
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">Bestemming *</Label>
                <Input placeholder="Bijv. Brussel-Centraal" value={form.destination_name}
                  onChange={e => setForm(f => ({...f, destination_name: e.target.value}))} className="rounded-xl" />
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">Datum</Label>
                <Input type="date" value={form.trip_date}
                  onChange={e => setForm(f => ({...f, trip_date: e.target.value}))} className="rounded-xl" />
              </div>
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">{tr("Vertrek")}</Label>
                <Input type="time" value={form.planned_departure}
                  onChange={e => setForm(f => ({...f, planned_departure: e.target.value}))} className="rounded-xl" />
              </div>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">{tr("Trein ID")}</Label>
                <Input placeholder="Bijv. IC1832" value={form.vehicle_id}
                  onChange={e => setForm(f => ({...f, vehicle_id: e.target.value}))} className="rounded-xl" />
              </div>
              <div>
                <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">Type</Label>
                <Input placeholder="IC / L / S / P" value={form.train_type}
                  onChange={e => setForm(f => ({...f, train_type: e.target.value}))} className="rounded-xl" />
              </div>
            </div>
            <div>
              <Label className="text-xs font-bold uppercase tracking-widest text-slate-400 mb-1 block">Notitie</Label>
              <Input placeholder="Optionele opmerking" value={form.notes}
                onChange={e => setForm(f => ({...f, notes: e.target.value}))} className="rounded-xl" />
            </div>
          </div>
          <DialogFooter className="grid grid-cols-1 gap-2 sm:flex">
            <Button variant="outline" onClick={() => setAddOpen(false)} className="rounded-xl">Annuleren</Button>
            <Button onClick={handleAdd} disabled={!canSubmitTrip} className="rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-bold">
              {addTrip.isPending ? <Loader2 size={16} className="animate-spin" /> : 'Opslaan'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!selectedTrip} onOpenChange={(open) => { if (!open) setSelectedTrip(null); }}>
        <DialogContent className="max-h-[calc(100dvh-1rem)] overflow-y-auto rounded-xl sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="text-xl font-black">{tr("Ritdetails")}</DialogTitle>
          </DialogHeader>
          {selectedTrip && (
            <div className="space-y-4 py-2">
              <div className="rounded-xl border border-slate-100 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-800/50">
                <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Route</p>
                <p className="mt-1 text-lg font-black text-slate-900 dark:text-white">{selectedTrip.route_label || tr('Onvolledige rit')}</p>
                <p className="mt-1 text-sm text-slate-500">{selectedTrip.display_summary?.secondary || selectedTrip.notes || tr('Geen extra samenvatting beschikbaar.')}</p>
              </div>

              <div className="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Datum</p>
                  <p className="mt-1 font-bold text-slate-900 dark:text-white">{selectedTrip.trip_date || tr('Niet opgeslagen')}</p>
                </div>
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Tijd</p>
                  <p className="mt-1 font-bold text-slate-900 dark:text-white">{selectedTrip.departure_display || selectedTrip.planned_departure || tr('Niet opgeslagen')}{selectedTrip.arrival_display ? ` → ${selectedTrip.arrival_display}` : ''}</p>
                </div>
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Trein")}</p>
                  <p className="mt-1 font-bold text-slate-900 dark:text-white">{tr(selectedTrip.train_label || selectedTrip.vehicle_id || 'Geen trein gekoppeld')}</p>
                </div>
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Status")}</p>
                  <p className="mt-1 font-bold text-slate-900 dark:text-white">{selectedTrip.status_label || selectedTrip.status || tr('Onbekend')}</p>
                </div>
              </div>

              {selectedTrip.messages?.length > 0 && (
                <div className="rounded-xl border border-amber-100 bg-amber-50 p-3 dark:border-amber-900/40 dark:bg-amber-900/20">
                  <p className="mb-2 text-xs font-black uppercase tracking-widest text-amber-700 dark:text-amber-200">{tr("Ontbrekende gegevens")}</p>
                  <div className="space-y-1">
                    {selectedTrip.messages.map((item: UnsafeBackendPayload, index: number) => (
                      <p key={`${item.section || 'msg'}-${index}`} className="text-xs font-bold text-amber-700 dark:text-amber-200">{item.message}</p>
                    ))}
                  </div>
                </div>
              )}

              {selectedTrip.planner_score?.overall && (
                <div className="rounded-xl border border-blue-100 bg-blue-50 p-3 dark:border-blue-900/40 dark:bg-blue-900/20">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <p className="text-[10px] font-black uppercase tracking-widest text-blue-500">{tr("Planner-score")}</p>
                      <p className="mt-1 text-sm font-bold text-blue-900 dark:text-blue-100">{selectedTrip.planner_score.score_label || selectedTrip.planner_score.label || tr('Opgeslagen routeplannerkeuze')}</p>
                    </div>
                    <Badge className="border-none bg-blue-600 text-white">{selectedTrip.planner_score.overall}%</Badge>
                  </div>
                </div>
              )}

              {Array.isArray(selectedTrip.segments) && selectedTrip.segments.length > 0 && (
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <div className="mb-3 flex items-center justify-between gap-3">
                    <div>
                      <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">{tr("Verbinding")}</p>
                      <p className="text-sm font-bold text-slate-600 dark:text-slate-300">{selectedTrip.segments.length} segment{selectedTrip.segments.length !== 1 ? 'en' : ''} opgeslagen vanuit de routeplanner.</p>
                    </div>
                    <Badge className="border-none bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">Timeline</Badge>
                  </div>
                  <div className="space-y-2">
                    {selectedTrip.segments.map((segment: UnsafeBackendPayload, index: number) => {
                      const segmentDelay = normalizeDelayFromSource(segment);
                      return (
                        <div key={`${segment.segment_index || index}-${segment.from || 'from'}-${segment.to || 'to'}`} className="rounded-lg bg-slate-50 p-2.5 dark:bg-slate-800/60">
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Segment {segment.segment_index || index + 1}</p>
                              <p className="truncate text-sm font-black text-slate-900 dark:text-white">{segment.from || tr('Onbekend')} → {segment.to || tr('Onbekend')}</p>
                              <p className="mt-0.5 text-xs font-bold text-slate-500">{segment.train_type || tr('Trein')} {segment.train_number || String(segment.train_id || '').replace('BE.NMBS.', '') || ''}</p>
                            </div>
                            <div className="shrink-0 text-right">
                              <p className="font-mono text-xs font-black text-slate-900 dark:text-white">{segment.departure_time || '—'} → {segment.arrival_time || '—'}</p>
                              <p className={cn('text-[11px] font-black', segmentDelay > 0 ? 'text-amber-600' : 'text-emerald-600')}>{segmentDelay > 0 ? `+${segmentDelay} min` : tr('op tijd')}</p>
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {selectedTrip.notes && (
                <div className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                  <p className="text-[10px] font-black uppercase tracking-widest text-slate-400">Notitie</p>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{selectedTrip.notes}</p>
                </div>
              )}
            </div>
          )}
          <DialogFooter className="grid grid-cols-1 gap-2 sm:flex">
            {selectedTrip?.can_open_train_detail && selectedTrip.vehicle_id && (
              <Button
                type="button"
                variant="outline"
                className="rounded-xl"
                onClick={() => { setSelectedTrainId(selectedTrip.vehicle_id); setSelectedTrip(null); }}
              >{tr("Treindetails openen")}</Button>
            )}
            <Button type="button" className="rounded-xl" onClick={() => setSelectedTrip(null)}>Sluiten</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {selectedTrainId && <TrainDetailSheet trainId={selectedTrainId} onClose={() => setSelectedTrainId(null)} />}

      <AlertDialog open={pendingDeleteTrip !== null} onOpenChange={(open) => { if (!open) setPendingDeleteTrip(null); }}>
        <AlertDialogContent className="max-w-md rounded-2xl">
          <AlertDialogHeader>
            <AlertDialogTitle>{tr("Rit verwijderen?")}</AlertDialogTitle>
            <AlertDialogDescription>{tr("Deze actie verwijdert de rit uit je persoonlijke historiek. Dit kan niet ongedaan gemaakt worden.")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={deleteTrip.isPending}>Annuleren</AlertDialogCancel>
            <AlertDialogAction
              onClick={confirmDelete}
              disabled={deleteTrip.isPending}
              className="bg-rose-600 text-white hover:bg-rose-700"
            >
              {deleteTrip.isPending ? tr('Verwijderen...') : tr('Verwijderen')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export default Trips;
