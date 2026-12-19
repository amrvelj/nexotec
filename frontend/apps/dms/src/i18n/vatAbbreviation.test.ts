import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// KAN-1236: the VAT abbreviation is spelled one way per language in every UI text — «MWST» in
// German (as the Swiss federal tax administration writes it), «TVA» in French, «IVA» in Italian,
// «VAT» in English. A string that writes «MwSt.», «Mwst», «M.W.St.», «MWST.-Satz», «T.V.A.»,
// «Tva», «I.V.A.», «Iva», «V.A.T.» or «Vat» fails here. Only the abbreviation is checked: the
// spelled-out word and the law's name («MWSTG») are not abbreviations of the tax.

const LOCALES = join(dirname(fileURLToPath(import.meta.url)), "locales");

type Rule = {
  canonical: string;
  // Every way of writing the abbreviation, whatever its case or dots; each hit must equal `canonical`.
  pattern: RegExp;
};

const RULES: Record<"de" | "fr" | "it" | "en", Rule> = {
  // «MWST.-Satz» is a stray dot before the hyphen: the compound is «MWST-Satz».
  de: { canonical: "MWST", pattern: /\bM\.?\s?W\.?\s?S\.?\s?T\b(?:\.-)?/gi },
  fr: { canonical: "TVA", pattern: /\bT\.\s?V\.\s?A\b\.?|\bTVA\b/gi },
  it: { canonical: "IVA", pattern: /\bI\.\s?V\.\s?A\b\.?|\bIVA\b/gi },
  en: { canonical: "VAT", pattern: /\bV\.\s?A\.\s?T\b\.?|\bVAT\b/gi },
};

function strings(
  node: unknown,
  path: string,
  out: Array<[string, string]>,
): void {
  if (typeof node === "string") out.push([path, node]);
  else if (node && typeof node === "object") {
    for (const [key, child] of Object.entries(node))
      strings(child, path ? `${path}.${key}` : key, out);
  }
}

function offences(lang: keyof typeof RULES): string[] {
  const { canonical, pattern } = RULES[lang];
  const found: string[] = [];
  for (const file of readdirSync(join(LOCALES, lang))
    .filter((f) => f.endsWith(".json"))
    .sort()) {
    const all: Array<[string, string]> = [];
    strings(
      JSON.parse(readFileSync(join(LOCALES, lang, file), "utf8")),
      "",
      all,
    );
    for (const [key, text] of all) {
      for (const hit of text.matchAll(pattern)) {
        // A trailing dot that only ends the sentence is not part of the abbreviation.
        const word = hit[0].replace(/\.$/, "");
        if (word !== canonical)
          found.push(`${lang}/${file} ${key}: «${hit[0]}» in «${text}»`);
      }
    }
  }
  return found;
}

describe("the VAT abbreviation has one spelling per language (KAN-1236)", () => {
  for (const lang of Object.keys(RULES) as Array<keyof typeof RULES>) {
    it(`${lang}: every UI text writes «${RULES[lang].canonical}»`, () => {
      expect(offences(lang)).toEqual([]);
    });
  }

  it("the check itself catches the other spellings", () => {
    const variants: Record<keyof typeof RULES, string[]> = {
      de: [
        "inkl. MwSt.",
        "MwSt-pflichtig",
        "Mwst",
        "M.W.St.",
        "mwst",
        "MwSt.-Satz",
        "MWST.-Satz",
      ],
      fr: ["T.V.A.", "Tva", "tva", "T.V.A"],
      it: ["I.V.A.", "Iva", "iva", "I.V.A"],
      en: ["V.A.T.", "Vat", "vat"],
    };
    for (const lang of Object.keys(variants) as Array<keyof typeof RULES>) {
      const { canonical, pattern } = RULES[lang];
      for (const v of variants[lang]) {
        const hits = [...v.matchAll(pattern)].map((m) =>
          m[0].replace(/\.$/, ""),
        );
        expect(hits.length, `${lang}: «${v}» is not seen`).toBeGreaterThan(0);
        expect(
          hits.every((h) => h === canonical),
          `${lang}: «${v}» passes`,
        ).toBe(false);
      }
      for (const ok of [
        canonical,
        `${canonical}-Satz`,
        `inkl. ${canonical}.`,
        `(${canonical})`,
      ]) {
        const hits = [...ok.matchAll(pattern)].map((m) =>
          m[0].replace(/\.$/, ""),
        );
        expect(
          hits.every((h) => h === canonical),
          `${lang}: «${ok}» is refused`,
        ).toBe(true);
      }
    }
    // The law's name is not the abbreviation of the tax.
    expect([..."Art. 28a MWSTG".matchAll(RULES.de.pattern)]).toEqual([]);
  });
});
