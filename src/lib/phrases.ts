import type { Language } from "@/lib/translations";
import { phraseDictionaries } from "@/lib/phrases.dictionaries";

// Module-level active language so tr() works everywhere: in components,
// helper functions and callbacks alike. The LanguageProvider keeps this in
// sync and remounts the tree on a language switch, so every tr() call site
// re-evaluates. Unknown phrases fall back to the Dutch source text, which
// keeps the UI usable even when a phrase is missing from a dictionary.
// Initialize from storage immediately so components that render outside or
// before the LanguageProvider (e.g. the skip link) use the right language.
let activeLanguage: Language = (() => {
  try {
    const saved = typeof window !== "undefined" ? window.localStorage.getItem("spoortracker-language") : null;
    return saved === "en" || saved === "fr" || saved === "nl" ? saved : "nl";
  } catch {
    return "nl";
  }
})();

export function setPhraseLanguage(lang: Language): void {
  activeLanguage = lang;
}

export function getPhraseLanguage(): Language {
  return activeLanguage;
}

export function tr(dutch: string): string {
  if (activeLanguage === "nl" || !dutch) return dutch;
  return phraseDictionaries[activeLanguage]?.[dutch] ?? dutch;
}
