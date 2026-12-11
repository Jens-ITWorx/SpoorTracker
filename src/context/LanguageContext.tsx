"use client";

import React, { createContext, useContext, useCallback, useEffect, useMemo, useState, ReactNode } from 'react';
import { translations, Language } from '@/lib/translations';
import { setPhraseLanguage, tr } from '@/lib/phrases';
import { safeGetLocalStorage, safeSetLocalStorage } from '@/lib/storage';

// Type `t` against the Dutch dictionary (the complete fallback) so a reference
// to a non-existent translation key fails the typecheck instead of rendering
// "undefined" in the UI.
export type TranslationDict = typeof translations.nl;

interface LanguageContextType {
  language: Language;
  setLanguage: (lang: Language) => void;
  t: TranslationDict;
  /** Phrase-level translator for inline copy; falls back to the Dutch source. */
  tr: typeof tr;
}

const LanguageContext = createContext<LanguageContextType | undefined>(undefined);
const STORAGE_KEY = 'spoortracker-language';

export const LanguageProvider = ({ children }: { children: ReactNode }) => {
  const [language, setLanguageState] = useState<Language>(() => {
    if (typeof window === 'undefined') return 'nl';
    const saved = safeGetLocalStorage(STORAGE_KEY);
    const initial = saved && saved in translations ? (saved as Language) : 'nl';
    setPhraseLanguage(initial);
    return initial;
  });

  const setLanguage = useCallback((lang: Language) => {
    setPhraseLanguage(lang);
    setLanguageState(lang);
    if (typeof window !== 'undefined') {
      safeSetLocalStorage(STORAGE_KEY, lang);
      document.documentElement.lang = lang;
    }
  }, []);

  useEffect(() => {
    setPhraseLanguage(language);
    document.documentElement.lang = language;
  }, [language]);

  const t = useMemo(() => mergeTranslations(translations.nl, translations[language] ?? translations.nl), [language]);

  return (
    <LanguageContext.Provider value={{ language, setLanguage, t, tr }}>
      {/* Remount the tree on language change so every tr() call site
          re-evaluates, including memoized components and module helpers. */}
      <React.Fragment key={language}>{children}</React.Fragment>
    </LanguageContext.Provider>
  );
};

export const useTranslation = () => {
  const context = useContext(LanguageContext);
  if (context === undefined) {
    throw new Error('useTranslation must be used within a LanguageProvider');
  }
  return context;
};

function mergeTranslations<T extends Record<string, UnsafeBackendPayload>>(fallback: T, override: Partial<T>): T {
  const output: Record<string, UnsafeBackendPayload> = { ...fallback };
  Object.entries(override ?? {}).forEach(([key, value]) => {
    const fallbackValue = output[key];
    if (
      value &&
      typeof value === 'object' &&
      !Array.isArray(value) &&
      fallbackValue &&
      typeof fallbackValue === 'object' &&
      !Array.isArray(fallbackValue)
    ) {
      output[key] = mergeTranslations(fallbackValue, value as Record<string, UnsafeBackendPayload>);
    } else if (value !== undefined && value !== null) {
      output[key] = value;
    }
  });
  return output as T;
}
