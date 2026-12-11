# SpoorTracker canonical design system

## Merk

SpoorTracker is een betrouwbaar Belgisch railway-intelligenceplatform. De interface combineert een stabiele railway-navy command rail met blauw-witte werksurfaces en schaarse indigo acties. De stijl is technisch, rustig en premium; informatie wint altijd van decoratie.

## Semantische tokens

Alle tokens bestaan in light en dark mode en worden als CSS custom properties aangeboden.

| Rol | Light | Dark | Gebruik |
|---|---|---|---|
| `background` | koel blauw-wit | near-black navy | appcanvas |
| `foreground` | ink | bijna wit | primaire tekst |
| `surface` | wit | navy-900 | kaarten |
| `surface-muted` | blauw-slate-50 | navy-850 | filters, lege zones |
| `surface-elevated` | wit | navy-800 | drawers, dialogs |
| `surface-inverse` | railway navy | licht blauw-wit | operationele banden |
| `border` | slate-200 | navy-slate-700 | rustige scheiding |
| `border-strong` | slate-300 | slate-600 | tabellen en controls |
| `primary` | indigo | helder indigo | primaire actie |
| `primary-hover` | donker indigo | licht indigo | hover/pressed |
| `railway-navy` | #07182d | #050f1d | navigatie/structuur |
| `success` | emerald | emerald-400 | op tijd/gezond/geslaagd |
| `warning` | amber | amber-400 | vertraging/waarschuwing |
| `danger` | rose/crimson | rose-400 | fout/afschaffing/kritiek |
| `stale` | slate | slate-400 | onbekend/verouderd |
| `diagnostic` | cyan | cyan-400 | fallback/diagnostiek |
| `focus` | indigo | sky-indigo | focusring |
| `map-surface` | licht kaartcanvas | gedempt navycanvas | kaartfallback/overlays |
| `chart-1..5` | indigo/cyan/emerald/amber/rose | lichtere equivalents | consistente charts |
| `sidebar` | railway navy | deeper navy | desktopcommand rail |
| `topbar` | wit/glas | ink | zoek- en accountbalk |
| `drawer` | wit | navy-850 | detailcontext |
| `table-header` | railway navy | navy-800 | scanbare datatabellen |

## Typografie

- Fontstack: Inter waar lokaal beschikbaar, daarna `ui-sans-serif`, `system-ui`, `Segoe UI`, sans-serif.
- Display: 32–44px desktop, 28–32px mobiel, gewicht 700–800, compacte tracking.
- Sectiekop: 20–24px, gewicht 650–750.
- Body: 14–16px, regelhoogte 1.5–1.65.
- Labels: 11–12px, semibold/bold, beperkte uppercase tracking.
- Tijden, KPI's en tabellen: `font-variant-numeric: tabular-nums`.
- Geen externe monospacefontpayload; systeem-monospace alleen voor logregels en technische identifiers.

## Grid en ruimte

- Desktop: 12 kolommen, 24px gutters, 32px paginamarge waar ruimte dit toelaat.
- Tablet: 8 kolommen, 16–24px gutters.
- Mobiel: vloeiende enkele kolom, 12–16px marge.
- Ritme: 8px basis en 4px subgrid voor compacte controls.
- Hoofdcontent scrollt; shell, topbar en desktopsidebar blijven binnen de viewport.

## Componentcontracten

- `AppShell`: enige plaats voor topbar, sidebar, mobiele navigatie en main-scroll.
- `PageHeader` + `PageActions`: titel, context en acties zonder page-local chrome.
- `Surface`: `default`, `muted`, `elevated`, `inverse`.
- `MetricCard`: label, waarde, context, trend en semantische tone; geen eigen berekeningen.
- `StatusBadge`: tekst én icoon/dot; betekenis nooit alleen via kleur.
- `DataSourceBadge`, `CoverageBadge`, `DataQualityBadge`: bron/provenance en kwaliteit expliciet.
- `FilterBar`, `SearchField`: labels en keyboardbediening verplicht.
- `LoadingState`, `EmptyState`, `ErrorState`: stabiele afmetingen en live-regionstatus.
- `DataTable` + `ResponsiveDataList`: desktopscanbaarheid, mobiele kaarten zonder horizontale paginaoverflow.
- `SplitPane`, `MapPanel`, `DetailDrawer`: kaart blijft zichtbaar, details maximaal circa 40–45% breed.
- `ChartCard`: tekstalternatief en periode/steekproef.
- `ConfirmationDialog` + `AdminDangerZone`: destructieve actie apart, expliciet en focus-safe.

## Responsive gedrag

- 1440×900 en 1280×800: volledige sidebar en brede grids.
- 1024×768 en 768×1024: compacte rail/drawer; geen samengeperste desktopkolommen.
- 390×844: bottomnav, full-width kaarten en detail-sheet; minimaal 44px touch targets.
- Interne horizontale scrolling is alleen toegestaan voor echte tabellen of compacte filterchips en mag geen zichtbare paginascroller veroorzaken.

## Accessibility en motion

- Skiplink, route-live-region, zichtbare 2px focusring en correcte dialogfocus.
- Icon-only controls hebben een accessible name en waar nodig tooltip.
- Status bevat tekst/icoon naast kleur.
- Contrast is minimaal WCAG AA voor normale tekst.
- Animaties verdwijnen bij `prefers-reduced-motion`; geen essentiële informatie is hover-only.

## Databetekenis

UI-componenten formatteren maar rekenen geen alternatieve domeinwaarden uit. `visible_train_count`, `active_train_count`, stale/positionless records, delayunits en rapportagedenominators blijven exact zoals vastgelegd in `docs/backend-data-contracts.md` en de backendtests.
