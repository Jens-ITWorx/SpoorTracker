import { toast } from 'sonner';
import { tr } from '@/lib/phrases';

/** Absolute deelbare URL voor een pad binnen de app (geen tokens of state). */
export function shareUrl(pathWithQuery: string, origin: string = window.location.origin): string {
  return new URL(pathWithQuery, origin).toString();
}

/** Deeplink naar een treindetail; `BE.NMBS.`-prefix blijft uit de URL. */
export function trainSharePath(trainId: string): string {
  const id = trainId.trim().replace(/^BE\.NMBS\./i, '');
  return `/trains/${encodeURIComponent(id)}`;
}

/** Deeplink naar het vertrekbord, optioneel voor één station. */
export function boardSharePath(station?: string | null): string {
  const clean = (station || '').trim();
  return clean ? `/board?station=${encodeURIComponent(clean)}` : '/board';
}

/** Kopieer een link naar het klembord en meld het resultaat. */
export async function copyShareLink(url: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(url);
    toast.success(tr('Link gekopieerd'));
    return true;
  } catch {
    // Geen klembordtoegang (bv. http zonder secure context): toon de link zelf.
    toast.info(tr('Kopieer deze link'), { description: url, duration: 10_000 });
    return false;
  }
}
