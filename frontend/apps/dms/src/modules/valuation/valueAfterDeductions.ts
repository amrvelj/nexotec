/** KAN-948 (Anto, 2026-12-25) — «Wert nach Abzügen»: the Rohwert less every deduction, the figure the
 * trade-in offer is negotiated from. `null` where there is none to show — no Rohwert entered, or a
 * figure withheld from a reader «ohne Preise» (KAN-872) — which a screen reads «—», never CHF 0.00. */
export function valueAfterDeductions(
  rawValue: string | number | null | undefined,
  deductions: readonly { amount: string | null }[],
): number | null {
  if (rawValue == null || rawValue === '' || deductions.some((d) => d.amount == null)) return null
  return deductions.reduce((left, d) => left - Number(d.amount), Number(rawValue))
}
