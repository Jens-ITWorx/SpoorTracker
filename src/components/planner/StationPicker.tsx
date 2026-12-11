import { useRef, useState, type RefObject } from "react";
import { Loader2, MapPin } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { tr } from "@/lib/phrases";
import { cn } from "@/lib/utils";

type StationPickerProps = {
  id: string;
  label: string;
  placeholder: string;
  value: string;
  suggestions: string[];
  loading?: boolean;
  failed?: boolean;
  inputRef?: RefObject<HTMLInputElement>;
  onChange: (value: string) => void;
  onSelect: (station: string) => void;
  onSubmit: () => void;
};

export default function StationPicker({
  id, label, placeholder, value, suggestions, loading, failed, inputRef, onChange, onSelect, onSubmit,
}: StationPickerProps) {
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const list = useRef<HTMLUListElement>(null);
  const expanded = open && value.trim().length >= 2;
  const active = expanded ? suggestions[activeIndex] : undefined;
  const choose = (station: string) => {
    onSelect(station);
    setActiveIndex(-1);
    setOpen(false);
  };

  return (
    <div className="min-w-0 space-y-1.5">
      <Label htmlFor={id} className="text-xs font-semibold text-muted-foreground">{label}</Label>
      <div className="relative">
        <MapPin aria-hidden="true" size={17} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-primary" />
        <Input
          id={id} ref={inputRef} role="combobox" autoComplete="off" aria-autocomplete="list"
          aria-expanded={expanded} aria-controls={expanded ? id + "-list" : undefined}
          aria-activedescendant={active ? id + "-option-" + activeIndex : undefined}
          value={value} placeholder={placeholder}
          className="h-11 rounded-xl border-input bg-surface pl-10 pr-8 text-base font-semibold"
          onFocus={() => { setActiveIndex(-1); setOpen(true); }}
          onBlur={() => setOpen(false)}
          onChange={(event) => { setActiveIndex(-1); setOpen(true); onChange(event.target.value); }}
          onKeyDown={(event) => {
            if (event.nativeEvent.isComposing) return;
            if (event.key === "Escape" && expanded) {
              event.preventDefault();
              setOpen(false);
              setActiveIndex(-1);
            } else if (event.key === "Enter") {
              event.preventDefault();
              if (active) choose(active);
              else { setOpen(false); onSubmit(); }
            } else if (suggestions.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
              event.preventDefault();
              const index = event.key === "ArrowDown" ? Math.min(activeIndex + 1, suggestions.length - 1)
                : activeIndex < 0 ? suggestions.length - 1 : Math.max(0, activeIndex - 1);
              setOpen(true);
              setActiveIndex(index);
              requestAnimationFrame(() => list.current?.children[index]?.scrollIntoView({ block: "nearest" }));
            }
          }}
        />
        {expanded && loading && <Loader2 aria-hidden="true" size={15} className="absolute right-3 top-1/2 -translate-y-1/2 animate-spin text-muted-foreground" />}
        {expanded && (
          <div className="absolute inset-x-0 top-full z-50 mt-1 overflow-hidden rounded-xl border border-border-strong bg-surface-elevated shadow-lg">
            <ul id={id + "-list"} ref={list} role="listbox" aria-label={label} className="max-h-56 overflow-y-auto">
              {suggestions.map((station, index) => (
                <li key={station} id={id + "-option-" + index} role="option" aria-selected={activeIndex === index}
                  className={cn("flex min-h-11 cursor-pointer items-center px-3 text-sm font-medium hover:bg-accent", activeIndex === index && "bg-accent text-accent-foreground")}
                  onMouseDown={(event) => event.preventDefault()} onClick={() => choose(station)}>
                  {station}
                </li>
              ))}
            </ul>
            {!suggestions.length && <p role="status" className="px-3 py-2 text-sm text-muted-foreground">
              {loading ? tr("Zoeken...") : failed ? tr("Stationsuggesties tijdelijk niet beschikbaar") : tr("Geen station gevonden")}
            </p>}
          </div>
        )}
      </div>
    </div>
  );
}
