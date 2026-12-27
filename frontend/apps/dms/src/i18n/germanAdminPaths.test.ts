import { describe, expect, it } from "vitest";
import de from "./locales/de";
import {
  ADMINISTRATION_ENTRIES,
  ADMINISTRATION_MENUS,
  ADVANCED_SECTIONS,
} from "../shared/administrationMenus";

// KAN-1680: a German text that sends the user to the admin area names it as the
// navigation does, «Verwaltung ›», never «Administration ›» (that is the FR and EN
// word, and the IT «Amministrazione»: their texts are left alone). Each step after
// it names an entry of the menu as the sidebar labels it: the menu («Betrieb»,
// «Erweitert», …), then one of its tabs or sections.
//
// What it cannot see: a path written without «›», or one that names the area
// only in running prose («in der Verwaltung»), which names no entry.

type LocaleTree = { [key: string]: string | LocaleTree };

function strings(tree: LocaleTree, prefix = ""): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key;
    return typeof value === "string"
      ? [[path, value] as [string, string]]
      : strings(value, path);
  });
}

const label = (labelKey: string): string =>
  labelKey
    .split(".")
    .reduce<string | LocaleTree>(
      (node, part) => (node as LocaleTree)[part],
      de as LocaleTree,
    ) as string;

const menus = new Map<string, Set<string>>([
  ...ADMINISTRATION_MENUS.map((menu): [string, Set<string>] => [
    label(menu.labelKey),
    new Set(menu.tabs.map((tab) => label(tab.labelKey))),
  ]),
  [
    label(ADMINISTRATION_ENTRIES[ADMINISTRATION_ENTRIES.length - 1].labelKey),
    new Set(ADVANCED_SECTIONS.map((section) => label(section.labelKey))),
  ],
]);

/** The steps of every «Verwaltung › A › B» in a text, up to the end of the path. */
export function adminPaths(text: string): string[][] {
  const paths: string[][] = [];
  for (const match of text.matchAll(
    /Verwaltung((?:\s›\s[^›.,;:»«()]*[^\s›.,;:»«()])+)/g,
  )) {
    paths.push(
      match[1]
        .split("›")
        .map((step) => step.trim())
        .filter(Boolean),
    );
  }
  return paths;
}

/** What is wrong with the admin paths a German text names. */
export function adminPathProblems(text: string): string[] {
  const problems: string[] = [];
  if (/Administration\s›/.test(text))
    problems.push(
      "«Administration ›» where the navigation says «Verwaltung ›»",
    );
  for (const [menu, entry] of adminPaths(text)) {
    const entries = menus.get(menu);
    if (!entries) problems.push(`«${menu}» is no menu of «Verwaltung»`);
    // The last step runs on into the sentence («… › Standardtexte an»): it begins with the entry's label.
    else if (
      entry !== undefined &&
      ![...entries].some(
        (name) =>
          entry === name ||
          (/^[\s<]/.test(entry.slice(name.length)) && entry.startsWith(name)),
      )
    )
      problems.push(`«${entry}» names no entry of «${menu}»`);
  }
  return problems;
}

describe("German texts name the admin area as the navigation does (KAN-1680)", () => {
  it("every «… ›» path to the admin area says «Verwaltung» and names entries that exist", () => {
    const found = strings(de as LocaleTree).flatMap(([key, text]) =>
      adminPathProblems(text).map((problem) => `${key}: ${problem}`),
    );
    expect(found).toEqual([]);
  });

  it("the navigation itself says «Verwaltung»", () => {
    expect(label("shell.nav.administration")).toBe("Verwaltung");
  });

  it("reports the shapes it names, and lets a right path through", () => {
    expect(
      adminPathProblems(
        "Verbinden Sie ihn unter Administration › Integrationen.",
      ),
    ).toHaveLength(1);
    expect(
      adminPathProblems("Unter «Verwaltung › Erweitert › Mails an Kontakte»."),
    ).toEqual([]);
    expect(
      adminPathProblems("Unter Verwaltung › Erweitert › Integrationen."),
    ).toEqual([]);
    expect(adminPathProblems("Unter Verwaltung › Betrieb › Benutzer.")).toEqual(
      [],
    );
    expect(
      adminPathProblems(
        "Schalten Sie sie unter Verwaltung › Betrieb › Kontaktgruppen ein.",
      ),
    ).toEqual([]);
    expect(
      adminPathProblems("Unter Verwaltung › Erweitert › Mailserver ein."),
    ).toEqual(["«Mailserver ein» names no entry of «Erweitert»"]);
    expect(
      adminPathProblems("Unter Verwaltung › Erweitert › Postfach."),
    ).toEqual(["«Postfach» names no entry of «Erweitert»"]);
    expect(
      adminPathProblems("Unter Verwaltung › Einstellungen › Mails."),
    ).toEqual(["«Einstellungen» is no menu of «Verwaltung»"]);
  });
});
