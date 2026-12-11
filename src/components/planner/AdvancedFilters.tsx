"use client";

import React, { useEffect, useMemo, useState } from 'react';
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { SlidersHorizontal, RotateCcw, TrainFront, Plus, Minus } from 'lucide-react';
import { DEFAULT_FILTERS, type PlannerFilters } from './preferences';
import { cn } from '@/lib/utils';
import { tr } from "@/lib/phrases";

interface AdvancedFiltersProps {
  isOpen: boolean;
  onClose: () => void;
  onApply: (filters: PlannerFilters) => void;
  value: PlannerFilters;
}

const TRAIN_TYPES = [
  { id: 'IC', label: 'IC', hint: 'InterCity' },
  { id: 'S', label: 'S', hint: 'Voorstadstrein' },
  { id: 'L', label: 'L', hint: 'Lokale trein' },
  { id: 'P', label: 'P', hint: 'Piekuurtrein' },
  { id: 'INT', label: 'INT', hint: tr('Internationaal') },
];

const AdvancedFilters = ({ isOpen, onClose, onApply, value }: AdvancedFiltersProps) => {
  const [filters, setFilters] = useState(value);

  useEffect(() => {
    if (isOpen) setFilters(value);
  }, [isOpen, value]);

  const activeSummary = useMemo(() => {
    const parts = [filters.onlyDirect ? tr('Alleen direct') : `Max. ${filters.maxTransfers} overstap${filters.maxTransfers === 1 ? '' : 'pen'}`];
    if (filters.platformBuffer !== DEFAULT_FILTERS.platformBuffer) parts.push(`${filters.platformBuffer} min overstaptijd`);
    if (filters.trainTypes.length !== DEFAULT_FILTERS.trainTypes.length || filters.trainTypes.some((type) => !DEFAULT_FILTERS.trainTypes.includes(type))) parts.push(filters.trainTypes.join(', '));
    return parts.join(' · ');
  }, [filters]);

  const handleApply = () => {
    onApply(filters);
    onClose();
  };

  const resetFilters = () => setFilters(DEFAULT_FILTERS);

  return (
    <Sheet open={isOpen} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="right" className="w-full overflow-y-auto p-0 sm:max-w-md">
        <SheetHeader className="border-b border-slate-100 p-5 pr-12 dark:border-slate-800">
          <div className="flex items-center gap-2">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-900/30 dark:text-blue-300">
              <SlidersHorizontal size={17} />
            </div>
            <div>
              <SheetTitle className="text-base font-black">{tr("Reisvoorkeuren")}</SheetTitle>
              <SheetDescription className="text-xs">{tr("Kies treintypes en hoeveel tijd je nodig hebt om over te stappen.")}</SheetDescription>
            </div>
          </div>
          <div className="mt-3 rounded-xl border border-blue-100 bg-blue-50 px-3 py-2 text-xs font-bold text-blue-700 dark:border-blue-900/40 dark:bg-blue-900/20 dark:text-blue-200">
            Actief: {activeSummary}
          </div>
        </SheetHeader>

        <div className="space-y-4 p-5">
          <section className="rounded-2xl border border-slate-100 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-start justify-between gap-3">
              <div>
                <Label className="text-sm font-black">{tr("Overstappen")}</Label>
                <p className="text-xs text-slate-500">{tr("Laat de planner minder of juist meer opties tonen.")}</p>
              </div>
              <Badge variant="outline" className="rounded-full text-[10px] font-black">{filters.onlyDirect ? tr('Direct') : `Max ${filters.maxTransfers}`}</Badge>
            </div>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_auto] sm:items-center">
              <div className="flex items-center gap-2 rounded-xl border border-slate-100 bg-slate-50 p-1 dark:border-slate-800 dark:bg-slate-800">
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={filters.onlyDirect || filters.maxTransfers <= 0}
                  onClick={() => setFilters(prev => ({ ...prev, maxTransfers: Math.max(0, prev.maxTransfers - 1), onlyDirect: false }))}
                  className="h-11 w-11 rounded-lg"
                  aria-label={tr("Minder overstappen")}
                >
                  <Minus size={14} />
                </Button>
                <Input
                  aria-label={tr("Maximaal aantal overstappen")} type="number"
                  value={filters.maxTransfers}
                  onChange={(e) => setFilters(prev => ({ ...prev, maxTransfers: Math.max(0, Math.min(10, parseInt(e.target.value) || 0)), onlyDirect: false }))}
                  min={0}
                  max={10}
                  disabled={filters.onlyDirect}
                  className="h-8 border-none bg-transparent text-center text-sm font-black shadow-none focus-visible:ring-0"
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  disabled={filters.onlyDirect || filters.maxTransfers >= 10}
                  onClick={() => setFilters(prev => ({ ...prev, maxTransfers: Math.min(10, prev.maxTransfers + 1), onlyDirect: false }))}
                  className="h-11 w-11 rounded-lg"
                  aria-label={tr("Meer overstappen")}
                >
                  <Plus size={14} />
                </Button>
              </div>
              <div className="flex items-center justify-between gap-2 rounded-xl bg-slate-50 px-3 py-2 dark:bg-slate-800 sm:justify-start">
                <span className="text-xs font-bold text-slate-500">{tr("Alleen direct")}</span>
                <Switch
                  aria-label={tr("Alleen direct")} checked={filters.onlyDirect}
                  onCheckedChange={(checked) => setFilters(prev => ({ ...prev, onlyDirect: checked, maxTransfers: checked ? 0 : Math.max(prev.maxTransfers, 1) }))}
                />
              </div>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {[0, 1, 2, 3].map((count) => (
                <button
                  key={count}
                  type="button"
                  onClick={() => setFilters(prev => ({ ...prev, maxTransfers: count, onlyDirect: count === 0 }))}
                  className={cn(
                    'min-h-11 rounded-full border px-2.5 py-1 text-xs font-black transition-colors disabled:cursor-not-allowed disabled:opacity-50',
                    (!filters.onlyDirect && filters.maxTransfers === count) || (filters.onlyDirect && count === 0)
                      ? 'border-blue-600 bg-blue-600 text-white'
                      : 'border-slate-200 bg-white text-slate-500 hover:text-slate-900 dark:border-slate-800 dark:bg-slate-950 dark:hover:text-white'
                  )}
                >
                  {count === 0 ? tr('Direct') : `Max ${count}`}
                </button>
              ))}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-100 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="mb-3 flex items-center gap-2">
              <TrainFront size={16} className="text-blue-500" />
              <div>
                <Label className="text-sm font-black">{tr("Treintypes")}</Label>
                <p className="text-xs text-slate-500">{tr("Kies welke types in de resultaten zichtbaar blijven.")}</p>
              </div>
            </div>
            <div className="mb-2 flex flex-wrap gap-1.5">
              <Button type="button" variant="ghost" size="sm" onClick={() => setFilters(prev => ({ ...prev, trainTypes: TRAIN_TYPES.map(t => t.id) }))} className="h-7 rounded-full px-3 text-[10px] font-black text-slate-500">{tr("Alles")}</Button>
              <Button type="button" variant="ghost" size="sm" onClick={() => setFilters(prev => ({ ...prev, trainTypes: DEFAULT_FILTERS.trainTypes }))} className="h-7 rounded-full px-3 text-[10px] font-black text-slate-500">Standaard</Button>
            </div>
            <div className="flex flex-wrap gap-2">
              {TRAIN_TYPES.map((type) => {
                const active = filters.trainTypes.includes(type.id);
                return (
                  <button
                    key={type.id}
                    type="button"
                    aria-pressed={active} title={type.hint}
                    onClick={() => {
                      setFilters(prev => {
                        const nextTypes = active
                          ? prev.trainTypes.filter(t => t !== type.id)
                          : [...prev.trainTypes, type.id];
                        return { ...prev, trainTypes: nextTypes.length ? nextTypes : [type.id] };
                      });
                    }}
                    className={cn(
                      'min-h-11 rounded-full border px-3 py-1.5 text-xs font-black transition-colors',
                      active ? 'border-blue-600 bg-blue-600 text-white shadow-sm' : 'border-slate-200 bg-white text-slate-500 hover:text-slate-900 dark:border-slate-800 dark:bg-slate-950 dark:hover:text-white'
                    )}
                  >
                    {type.label}
                  </button>
                );
              })}
            </div>
          </section>

          <section className="rounded-2xl border border-slate-100 bg-white p-3 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <Label className="text-sm font-black">{tr("Minimale overstaptijd")}</Label>
            <p className="mb-3 text-xs text-slate-500">{tr("Gebruik dit als je meer marge wilt bij overstappen.")}</p>
            <div className="grid grid-cols-[1fr_auto] items-center gap-3">
              <Input
                aria-label={tr("Minimale overstaptijd")} type="number"
                value={filters.platformBuffer}
                onChange={(e) => setFilters(prev => ({ ...prev, platformBuffer: Math.min(30, Math.max(0, parseInt(e.target.value) || 0)) }))}
                min={0}
                max={30}
                className="h-9 rounded-xl"
              />
              <span className="text-xs font-black text-slate-400">minuten</span>
            </div>
          </section>
        </div>

        <div className="sticky bottom-0 flex items-center justify-between gap-3 border-t border-slate-100 bg-white/95 p-4 backdrop-blur dark:border-slate-800 dark:bg-slate-950/95">
          <Button variant="ghost" onClick={resetFilters} className="rounded-xl gap-2 text-slate-500">
            <RotateCcw size={14} /> Standaard
          </Button>
          <div className="flex gap-2">
            <Button variant="outline" onClick={onClose} className="rounded-xl">Annuleren</Button>
            <Button onClick={handleApply} className="rounded-xl bg-blue-600 font-bold text-white hover:bg-blue-700">Toepassen</Button>
          </div>
        </div>
      </SheetContent>
    </Sheet>
  );
};

export default AdvancedFilters;
