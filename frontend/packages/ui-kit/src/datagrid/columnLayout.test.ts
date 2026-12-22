import { describe, expect, it } from 'vitest'
import {
  applyColumnPreset,
  defaultColumnLayout,
  fitAutoColumns,
  hasOwnColumnChoice,
  registryFromColumns,
  resetColumnChoice,
  reorderColumn,
  resizeColumn,
  resolveColumnLayout,
  toggleColumnVisibility,
  togglePinned,
  type ColumnRegistryEntry,
} from './columnLayout'

const REGISTRY: ColumnRegistryEntry[] = [
  { id: 'number', label: 'Number', defaultVisible: true, locked: true },
  { id: 'name', label: 'Name', defaultVisible: true },
  { id: 'city', label: 'City', defaultVisible: true },
  { id: 'internalNote', label: 'Internal note', defaultVisible: false },
]

describe('defaultColumnLayout', () => {
  it('shows every defaultVisible column and hides the rest, in registry order', () => {
    const layout = defaultColumnLayout(REGISTRY)
    expect(layout.order).toEqual(['number', 'name', 'city', 'internalNote'])
    expect(layout.hidden).toEqual(['internalNote'])
  })
})

describe('resolveColumnLayout', () => {
  it('drops a column the registry no longer knows about', () => {
    const layout = { order: ['number', 'name', 'retiredColumn', 'city'], hidden: [], widths: {}, pinnedLeft: [] }
    const resolved = resolveColumnLayout(REGISTRY, layout)
    expect(resolved.visibleOrder).not.toContain('retiredColumn')
  })

  it('appends a registry column missing from a stale saved order, at the end', () => {
    const layout = { order: ['name', 'number'], hidden: [], widths: {}, pinnedLeft: [] }
    const resolved = resolveColumnLayout(REGISTRY, layout)
    expect(resolved.visibleOrder).toEqual(['name', 'number', 'city', 'internalNote'])
  })

  it('re-asserts a locked column visible even against a stale hidden list', () => {
    const layout = { order: REGISTRY.map((c) => c.id), hidden: ['number'], widths: {}, pinnedLeft: [] }
    const resolved = resolveColumnLayout(REGISTRY, layout)
    expect(resolved.visibleOrder).toContain('number')
    expect(resolved.hiddenIds.has('number')).toBe(false)
  })

  it('drops a stale hidden/pinned id the registry no longer knows about', () => {
    const layout = { order: ['number', 'name'], hidden: ['deletedColumn'], widths: {}, pinnedLeft: ['deletedColumn'] }
    const resolved = resolveColumnLayout(REGISTRY, layout)
    expect(resolved.hiddenIds.has('deletedColumn')).toBe(false)
    expect(resolved.pinnedLeftIds.has('deletedColumn')).toBe(false)
  })
})

describe('toggleColumnVisibility', () => {
  it('hides a visible column and shows a hidden one', () => {
    const layout = defaultColumnLayout(REGISTRY)
    const hidden = toggleColumnVisibility(layout, 'name', false)
    expect(hidden.hidden).toContain('name')
    const shown = toggleColumnVisibility(hidden, 'name', false)
    expect(shown.hidden).not.toContain('name')
  })

  it('refuses to hide a locked column', () => {
    const layout = defaultColumnLayout(REGISTRY)
    const attempt = toggleColumnVisibility(layout, 'number', true)
    expect(attempt).toBe(layout) // unchanged, same reference
  })
})

describe('reorderColumn', () => {
  it('moves a column to sit immediately before another', () => {
    const layout = defaultColumnLayout(REGISTRY)
    const reordered = reorderColumn(layout, 'city', 'number')
    expect(reordered.order).toEqual(['city', 'number', 'name', 'internalNote'])
  })

  it('moves a column to the end when beforeId is null', () => {
    const layout = defaultColumnLayout(REGISTRY)
    const reordered = reorderColumn(layout, 'number', null)
    expect(reordered.order).toEqual(['name', 'city', 'internalNote', 'number'])
  })
})

describe('resizeColumn', () => {
  it('records a width override, clamped to a sane minimum', () => {
    const layout = defaultColumnLayout(REGISTRY)
    expect(resizeColumn(layout, 'name', 240).widths.name).toBe(240)
    expect(resizeColumn(layout, 'name', 10).widths.name).toBe(60)
  })
})

describe('togglePinned', () => {
  it('pins and unpins a column', () => {
    const layout = defaultColumnLayout(REGISTRY)
    const pinned = togglePinned(layout, 'name')
    expect(pinned.pinnedLeft).toContain('name')
    const unpinned = togglePinned(pinned, 'name')
    expect(unpinned.pinnedLeft).not.toContain('name')
  })
})

describe("automatic columns (ADR-377 (6), KAN-1204 PR 4b)", () => {
  const cols = [
    { id: "nr", width: 80 },
    { id: "name", width: 200 },
    { id: "colour", width: 100, auto: 2 },
    { id: "gear", width: 70, auto: 3 },
    { id: "km", width: 90, auto: 1 },
  ];

  it("joins the automatic columns by rank while they fit; the others are always drawn", () => {
    expect([...fitAutoColumns(cols, 1000)]).toEqual([]);
    // 280 fixed + km 90 = 370; + colour 100 = 470; gear 70 would make 540.
    expect([...fitAutoColumns(cols, 500)].sort()).toEqual(["gear"]);
    expect([...fitAutoColumns(cols, 300)].sort()).toEqual(["colour", "gear", "km"]);
  });

  it("never lets a later rank skip past one that did not fit", () => {
    // km (90) fits in 380, colour (100) does not; gear (70) would fit but stays out behind it.
    expect([...fitAutoColumns(cols, 380)].sort()).toEqual(["colour", "gear"]);
  });

  it("draws every column while the width is unknown", () => {
    expect(fitAutoColumns(cols, null).size).toBe(0);
  });

  const registry: ColumnRegistryEntry[] = [
    { id: "nr", label: "Nr.", defaultVisible: true, locked: true },
    { id: "colour", label: "Farbe", defaultVisible: true, auto: true },
    { id: "seller", label: "Gekauft von", defaultVisible: false },
  ];

  it("the user's own choice: a column switched off or on against the defaults, «Wieder automatisch» drops it", () => {
    const base = defaultColumnLayout(registry);
    expect(base.hidden).toEqual(["seller"]);
    expect(hasOwnColumnChoice(registry, base)).toBe(false);
    const off = toggleColumnVisibility(base, "colour", false);
    expect(hasOwnColumnChoice(registry, off)).toBe(true);
    const on = toggleColumnVisibility(base, "seller", false);
    expect(hasOwnColumnChoice(registry, on)).toBe(true);
    const moved = { ...off, widths: { colour: 120 }, order: ["colour", "nr", "seller"] };
    expect(resetColumnChoice(registry, moved)).toEqual({ ...moved, hidden: ["seller"], shown: [] });
    expect(hasOwnColumnChoice(registry, resetColumnChoice(registry, moved))).toBe(false);
  });

  it("an automatic column switched off and on again is pinned on; «Wieder automatisch» unpins it (Anto, 22.12.2026)", () => {
    const base = defaultColumnLayout(registry);
    const off = toggleColumnVisibility(base, "colour", false, true);
    expect([off.hidden, off.shown]).toEqual([["seller", "colour"], []]);
    const pinned = toggleColumnVisibility(off, "colour", false, true);
    expect([pinned.hidden, pinned.shown]).toEqual([["seller"], ["colour"]]);
    expect(hasOwnColumnChoice(registry, pinned)).toBe(true);
    const reset = resetColumnChoice(registry, pinned);
    expect([reset.hidden, reset.shown]).toEqual([["seller"], []]);
    expect(hasOwnColumnChoice(registry, reset)).toBe(false);
    // A column that is not automatic gains no pin, and a layout saved before keeps its shape.
    expect("shown" in toggleColumnVisibility(base, "seller", false)).toBe(false);
  });

  it("an automatic column the width leaves out is pinned on by one tick; switched off again it is unpinned (KAN-1305)", () => {
    const base = defaultColumnLayout(registry);
    const pinned = toggleColumnVisibility(base, "colour", false, true, true);
    expect([pinned.hidden, pinned.shown]).toEqual([["seller"], ["colour"]]);
    const off = toggleColumnVisibility(pinned, "colour", false, true, false);
    expect([off.hidden, off.shown]).toEqual([["seller", "colour"], []]);
    // «Left out» means nothing for a column that is not automatic: a tick hides it as before.
    expect(toggleColumnVisibility(base, "nr2", false, false, true).hidden).toEqual(["seller", "nr2"]);
  });

  it("a preset pins the automatic columns it names and drops earlier pins (KAN-1305)", () => {
    const reg: ColumnRegistryEntry[] = [
      ...registry,
      { id: "gear", label: "Getriebe", defaultVisible: true, auto: true },
    ];
    const pinned = { ...defaultColumnLayout(reg), shown: ["gear"] };
    const applied = applyColumnPreset(reg, pinned, ["nr", "colour"]);
    expect([applied.hidden, applied.shown]).toEqual([["seller", "gear"], ["colour"]]);
    expect(hasOwnColumnChoice(reg, applied)).toBe(true);
    // A list without automatic columns keeps a layout's old shape.
    expect("shown" in applyColumnPreset([registry[0], registry[2]], defaultColumnLayout([registry[0], registry[2]]), ["nr"])).toBe(false);
  });

  it("an automatic column is shown by default even if marked not visible by default: one reading for the defaults and «Wieder automatisch»", () => {
    const reg: ColumnRegistryEntry[] = [{ id: "colour", label: "Farbe", defaultVisible: false, auto: true }];
    expect(defaultColumnLayout(reg).hidden).toEqual([]);
    expect(hasOwnColumnChoice(reg, defaultColumnLayout(reg))).toBe(false);
  });

  it("registryFromColumns carries a column's automatic rank as `auto`", () => {
    expect(
      registryFromColumns([
        { id: "nr", header: "Nr.", meta: { locked: true } },
        { id: "colour", header: "Farbe", meta: { auto: 2 } },
        { id: "seller", header: "Gekauft von", meta: { defaultVisible: false } },
      ]),
    ).toEqual([
      { id: "nr", label: "Nr.", defaultVisible: true, locked: true },
      { id: "colour", label: "Farbe", defaultVisible: true, locked: undefined, auto: true },
      { id: "seller", label: "Gekauft von", defaultVisible: false, locked: undefined },
    ]);
  });
});
