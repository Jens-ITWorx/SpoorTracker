import { describe, expect, it } from "vitest";
import { translations } from "./translations";
import { phraseDictionaries } from "./phrases.dictionaries";
import { setPhraseLanguage, tr } from "./phrases";

function flattenKeys(obj: Record<string, unknown>, prefix = ""): string[] {
  return Object.entries(obj).flatMap(([key, value]) =>
    value && typeof value === "object"
      ? flattenKeys(value as Record<string, unknown>, `${prefix}${key}.`)
      : [`${prefix}${key}`],
  );
}

describe("translations", () => {
  const nlKeys = new Set(flattenKeys(translations.nl));

  it.each(["en", "fr"] as const)("%s dictionary mirrors every Dutch key", (lang) => {
    const langKeys = new Set(flattenKeys(translations[lang]));
    const missing = [...nlKeys].filter((key) => !langKeys.has(key));
    const extra = [...langKeys].filter((key) => !nlKeys.has(key));
    // The language context falls back to Dutch for missing keys, which would
    // silently produce a mixed-language UI. Keep the dictionaries in lockstep.
    expect(missing).toEqual([]);
    expect(extra).toEqual([]);
  });

  it("has no empty translation values", () => {
    for (const lang of ["nl", "en", "fr"] as const) {
      for (const key of flattenKeys(translations[lang])) {
        const value = key.split(".").reduce<unknown>(
          (acc, part) => (acc as Record<string, unknown>)?.[part],
          translations[lang],
        );
        expect(String(value ?? "").trim(), `${lang}:${key}`).not.toBe("");
      }
    }
  });
});

describe("phrase dictionaries", () => {
  it("en and fr cover the same Dutch phrases with non-empty values", () => {
    const enKeys = Object.keys(phraseDictionaries.en).sort();
    const frKeys = Object.keys(phraseDictionaries.fr).sort();
    expect(enKeys).toEqual(frKeys);
    expect(enKeys.length).toBeGreaterThan(400);
    for (const lang of ["en", "fr"] as const) {
      for (const [nl, value] of Object.entries(phraseDictionaries[lang])) {
        expect(value.trim(), `${lang}:${nl}`).not.toBe("");
      }
    }
  });

  it("tr() translates known phrases and falls back to Dutch for unknown ones", () => {
    setPhraseLanguage("en");
    expect(tr("Vertrekbord")).toBe("Departure board");
    expect(tr("Onbekende zin die nergens staat")).toBe("Onbekende zin die nergens staat");
    setPhraseLanguage("fr");
    expect(tr("Storingen")).toBe("Perturbations");
    setPhraseLanguage("nl");
    expect(tr("Vertrekbord")).toBe("Vertrekbord");
  });
});
