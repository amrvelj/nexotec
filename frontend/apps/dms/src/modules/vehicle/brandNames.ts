// KAN-948 (Anto, 2026-12-25) — a make typed by hand against the catalogue's brands: the seller's
// «Volkswagen» and the catalogue's «VW» are one brand, and Stock and the valuations name it the same.
// The browser only proposes and spells; the server stores what it is sent.

/** A brand's second names, by the catalogue's name in `fold`ed letters. Fixed in the program, never
 * maintained by a Betrieb; a name is added here, with its test. */
const SECOND_NAMES: Readonly<Record<string, readonly string[]>> = { vw: ['Volkswagen'] }

/** At most this many brands are proposed at once. */
export const MAX_SUGGESTIONS = 8

/** One name whatever its letters: case, accents and the spaces around and between words. */
const fold = (text: string): string =>
  text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim().replace(/\s+/g, ' ')

/** `fold`, with a hyphen read as a space: «mercedes b» begins «Mercedes-Benz». */
const words = (text: string): string => fold(text.replace(/-/g, ' '))

const secondNames = (brand: string): readonly string[] => SECOND_NAMES[fold(brand)] ?? []

/** The catalogue's brands what is typed may mean, in the catalogue's order: those whose name (or
 * second name) begins with it first, then those with a later word that does. */
export function suggestBrands(typed: string, brands: readonly string[]): string[] {
  const start = words(typed)
  if (!start) return []
  const begins = (brand: string) => [brand, ...secondNames(brand)].some((name) => words(name).startsWith(start))
  const continues = (brand: string) => words(brand).includes(` ${start}`)
  const unique = [...new Set(brands)]
  return [...unique.filter(begins), ...unique.filter((brand) => !begins(brand) && continues(brand))].slice(0, MAX_SUGGESTIONS)
}

/** The catalogue's name for a brand typed in full, by its own name or a second one — `null` for
 * anything else, which stays as typed. */
export function catalogueBrandName(typed: string, brands: readonly string[]): string | null {
  const name = fold(typed)
  if (!name) return null
  return (
    brands.find((brand) => fold(brand) === name) ??
    brands.find((brand) => secondNames(brand).some((second) => fold(second) === name)) ??
    null
  )
}
