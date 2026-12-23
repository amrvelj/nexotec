// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider, NumberInput } from "@mantine/core";
import { PROCESS_BAR_NO_FOOT, StickyActionFooter, processBarScrollArea } from "./StickyActionFooter";
import { semantic, slate, zIndex } from "../tokens";
import { testTheme } from "../test/testTheme";

// KAN-305 — the configurator's number fields scrolled over the sticky save
// footer: Mantine's NumberInput spinners are positioned elements and the
// footer had no stacking level, so they were painted on top of "Konfiguration
// speichern". jsdom has no layout or painting, so this pins the styles that
// make the browser stack the footer above its siblings; the PR carries the
// screenshot.

describe("StickyActionFooter — stacks above the content scrolling under it (KAN-305)", () => {
  it("is sticky at the bottom with its own stacking level from the tokens", () => {
    render(
      <MantineProvider theme={testTheme}>
        <NumberInput label="Leergewicht" defaultValue={1500} />
        <StickyActionFooter
          exitAction={<button type="button">Abbrechen</button>}
          mainAction={{ label: "Speichern", notReady: null, onClick: () => {}, onNotReady: () => {} }}
        />
      </MantineProvider>,
    );

    const footer = screen.getByRole("button", { name: "Speichern" }).closest("[data-process-bar]") as HTMLElement;
    expect(footer.style.position).toBe("sticky");
    // KAN-1293: lower by the foot the scroll area names; with none named, 0.
    expect(footer.style.bottom).toBe("calc(-1 * var(--process-bar-foot, 0px))");
    expect(footer.style.zIndex).toBe(String(zIndex.stickyBar));
    expect(zIndex.stickyBar).toBeGreaterThan(0);
  });
});

// KAN-1293 — the shell's <main> has bottom padding, and a sticky bar stopped at its inner edge:
// content showed in a strip beneath the bar. The bar sticks lower by the foot the scroll area
// names. jsdom lays nothing out: `e2e-layout/processBarFoot.layout.ts` measures it in a browser.
describe("StickyActionFooter — sticks to the real bottom of a padded scroll area (KAN-1293)", () => {
  it("a scroll area names its bottom padding, and a nested one without padding names none", () => {
    expect(processBarScrollArea(60)).toEqual({ "--process-bar-foot": "60px" });
    expect(PROCESS_BAR_NO_FOOT).toEqual({ "--process-bar-foot": "0px" });
  });
});

// KAN-1208 (UIR-05 PR 1; ADR-378) — the process bar: way out · what is missing · «Weiter» ·
// the main action, which is pale until ready and never disabled.
describe("StickyActionFooter — the process bar (ADR-378)", () => {
  function bar(overrides: Partial<{ ready: boolean; onClick: () => void; onNotReady: () => void; onNext: () => void }> = {}) {
    const { ready = false, onClick = () => {}, onNotReady = () => {}, onNext = () => {} } = overrides;
    return (
      <MantineProvider theme={testTheme}>
        <StickyActionFooter
          exitAction={<button type="button">Später weitermachen</button>}
          nextAction={{ label: "Weiter", onClick: onNext }}
          mainAction={{ label: "Offerte erstellen", notReady: ready ? null : { words: "Es fehlt noch: Kunde" }, onClick, onNotReady }}
        />
      </MantineProvider>
    );
  }

  it("lays the parts out in the one order: way out, words, Weiter, main action — and no string of its own", () => {
    const { container } = render(bar());
    const processBar = container.querySelector("[data-process-bar]") as HTMLElement;

    const buttons = Array.from(processBar.querySelectorAll("button")).map((b) => b.textContent);
    expect(buttons).toEqual(["Später weitermachen", "Weiter", "Offerte erstellen"]);
    const text = processBar.textContent ?? "";
    expect(text.indexOf("Später weitermachen")).toBeLessThan(text.indexOf("Es fehlt noch: Kunde"));
    expect(text.indexOf("Es fehlt noch: Kunde")).toBeLessThan(text.indexOf("Weiter"));
    expect(text).toBe("Später weitermachenEs fehlt noch: KundeWeiterOfferte erstellen");
  });

  it("draws «Weiter» as an outline and the main action as the one filled button", () => {
    render(bar({ ready: true }));
    expect(screen.getByRole("button", { name: "Weiter" })).toHaveAttribute("data-variant", "outline");
    expect(screen.getByRole("button", { name: "Offerte erstellen" })).toHaveAttribute("data-variant", "filled");
  });

  it("keeps the main action pale but enabled and focusable until ready", async () => {
    render(bar());
    const main = screen.getByRole("button", { name: "Offerte erstellen" });

    expect(main).toBeEnabled();
    expect(main).not.toHaveAttribute("aria-disabled", "true");
    expect(main.style.opacity).toBe("0.55");
    expect(main).toHaveAttribute("data-ready", "false");
    expect(main).toHaveAccessibleDescription("Es fehlt noch: Kunde");
    await userEvent.tab();
    await userEvent.tab();
    await userEvent.tab();
    expect(main).toHaveFocus();
  });

  it("pressed too early says what is missing, as an alert, and goes there instead of acting", async () => {
    const onClick = vi.fn();
    const onNotReady = vi.fn();
    render(bar({ onClick, onNotReady }));
    expect(screen.queryByRole("alert")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Offerte erstellen" }));

    expect(onClick).not.toHaveBeenCalled();
    expect(onNotReady).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert")).toHaveTextContent("Es fehlt noch: Kunde");
  });

  it("says it grey while not ready, and in red with its own words once pressed too early", async () => {
    render(
      <MantineProvider theme={testTheme}>
        <StickyActionFooter
          exitAction={<button type="button">Abbrechen</button>}
          mainAction={{
            label: "Offerte erstellen",
            notReady: { words: "Noch offen: Kunde", pressedWords: "Es fehlt noch: Kunde" },
            onClick: () => {},
            onNotReady: () => {},
          }}
        />
      </MantineProvider>,
    );
    const words = screen.getByText("Noch offen: Kunde");
    expect(words.style.color).toBe(slate[5]);
    expect(screen.queryByText("Es fehlt noch: Kunde")).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Offerte erstellen" }));

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Es fehlt noch: Kunde");
    expect(alert.style.color).toBe(semantic.destructive.text);
    expect(screen.queryByText("Noch offen: Kunde")).toBeNull();
  });

  it("says it again on a second early press", async () => {
    render(bar());
    const main = screen.getByRole("button", { name: "Offerte erstellen" });
    await userEvent.click(main);
    const first = screen.getByRole("alert");

    await userEvent.click(main);

    expect(screen.getByRole("alert")).not.toBe(first);
    expect(screen.getByRole("alert")).toHaveTextContent("Es fehlt noch: Kunde");
  });

  it("takes the free height above it, so a short page still has it at the bottom", () => {
    const { container } = render(bar());
    const processBar = container.querySelector("[data-process-bar]") as HTMLElement;
    expect(processBar.style.marginTop).toBe("auto");
    expect(processBar.style.position).toBe("sticky");
    expect(processBar.style.bottom).toBe("calc(-1 * var(--process-bar-foot, 0px))");
  });

  it("acts once ready, and is no longer pale", async () => {
    const onClick = vi.fn();
    const onNotReady = vi.fn();
    render(bar({ ready: true, onClick, onNotReady }));
    const main = screen.getByRole("button", { name: "Offerte erstellen" });

    expect(main.style.opacity).toBe("");
    await userEvent.click(main);

    expect(onClick).toHaveBeenCalledTimes(1);
    expect(onNotReady).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("calls «Weiter» on its own", async () => {
    const onNext = vi.fn();
    render(bar({ onNext }));
    await userEvent.click(screen.getByRole("button", { name: "Weiter" }));
    expect(onNext).toHaveBeenCalledTimes(1);
  });
});

// KAN-1208 (UIR-05 PR 4) — the shapes the bar refuses at compile time: a bar without its way out,
// and a main action «not ready» without words, which would press silently. `tsc` checks these
// (`@ts-expect-error` fails the build when the line compiles); the render only proves they run.
describe("StickyActionFooter — what does not compile (KAN-1208)", () => {
  it("needs a way out, and words whenever the main action is not ready", () => {
    const main = { label: "Speichern", onClick: () => {}, onNotReady: () => {} };
    render(
      <MantineProvider theme={testTheme}>
        {/* @ts-expect-error — every process has its way out at the left (ADR-378 (1)). */}
        <StickyActionFooter mainAction={{ ...main, notReady: null }} />
        {/* @ts-expect-error — the way out is an element, never left out by a condition. */}
        <StickyActionFooter exitAction={null} mainAction={{ ...main, notReady: null }} />
        {/* @ts-expect-error — «not ready» always says why. */}
        <StickyActionFooter exitAction={<span>Abbrechen</span>} mainAction={{ ...main, notReady: {} }} />
        {/* @ts-expect-error — no `ready` flag beside the words: the words are the state. */}
        <StickyActionFooter exitAction={<span>Abbrechen</span>} mainAction={{ ...main, ready: false, notReady: null }} />
        {/* @ts-expect-error — the old caller-drawn action is gone (UIR-05 moved every process). */}
        <StickyActionFooter exitAction={<span>Abbrechen</span>} primaryAction={<button type="button">Speichern</button>} />
      </MantineProvider>,
    );
    expect(screen.getAllByText("Abbrechen")).toHaveLength(3);
  });

  it("a step with no act of its own has only its way out", () => {
    const { container } = render(
      <MantineProvider theme={testTheme}>
        <StickyActionFooter exitAction={<button type="button">Abbrechen</button>} />
      </MantineProvider>,
    );
    const buttons = Array.from((container.querySelector("[data-process-bar]") as HTMLElement).querySelectorAll("button"));
    expect(buttons.map((b) => b.textContent)).toEqual(["Abbrechen"]);
  });
});

// KAN-1208 (UIR-05 PR 5; Anto, 21.12.2026) — a guide of steps: «Zurück», subtle, just before «Weiter».
describe("StickyActionFooter — «Zurück» in a guide of steps (KAN-1208)", () => {
  it("draws «Zurück» subtle between the words and «Weiter», and calls it on its own", async () => {
    const onBack = vi.fn();
    const { container } = render(
      <MantineProvider theme={testTheme}>
        <StickyActionFooter
          exitAction={<button type="button">Neu beginnen</button>}
          backAction={{ label: "Zurück", onClick: onBack }}
          nextAction={{ label: "Weiter", onClick: () => {} }}
          mainAction={{ label: "Aufnehmen", notReady: { words: "Noch offen: Gruppe" }, onClick: () => {}, onNotReady: () => {} }}
        />
      </MantineProvider>,
    );
    const processBar = container.querySelector("[data-process-bar]") as HTMLElement;
    expect(Array.from(processBar.querySelectorAll("button")).map((b) => b.textContent)).toEqual(["Neu beginnen", "Zurück", "Weiter", "Aufnehmen"]);
    expect(screen.getByRole("button", { name: "Zurück" })).toHaveAttribute("data-variant", "subtle");
    // On a narrow window the buttons wrap onto a second line, right-aligned, never past the bar.
    const actions = processBar.querySelector("[data-process-actions]") as HTMLElement;
    expect(actions.style.flexWrap).toBe("wrap");
    expect(actions.style.justifyContent).toBe("flex-end");
    expect(actions.style.maxWidth).toBe("100%");
    // A label longer than the bar wraps onto a second line instead of being clipped (KAN-1208 PR 6:
    // «Ohne Konfigurator von Hand erfassen» at 420 px).
    const label = screen.getByRole("button", { name: "Zurück" }).querySelector(".mantine-Button-label") as HTMLElement;
    expect(label.style.whiteSpace).toBe("normal");
    for (const name of ["Weiter", "Aufnehmen"]) {
      expect(screen.getByRole("button", { name }).querySelector<HTMLElement>(".mantine-Button-label")!.style.whiteSpace).toBe("normal");
    }
    await userEvent.click(screen.getByRole("button", { name: "Zurück" }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});


// KAN-1263 — the stock take-in's second step says in the bar that nothing is missing and what
// comes later; the words stand where «what is missing» stands, grey, never as an alert.
describe("StickyActionFooter — words once ready (KAN-1263)", () => {
  const bar = (notReady: { words: string } | null) => (
    <MantineProvider theme={testTheme}>
      <StickyActionFooter
        exitAction={<button type="button">Abbrechen</button>}
        mainAction={{ label: "Ins Lager aufnehmen", notReady, readyWords: "Alles da.", onClick: () => {}, onNotReady: () => {} }}
      />
    </MantineProvider>
  );

  it("says them grey once ready, and the main action is not described by them as missing", () => {
    render(bar(null));
    const words = screen.getByText("Alles da.");
    expect(words.style.color).toBe(slate[5]);
    expect(words).not.toHaveAttribute("role");
    expect(screen.getByRole("button", { name: "Ins Lager aufnehmen" })).not.toHaveAttribute("aria-describedby");
  });

  it("says what is missing instead while not ready", () => {
    render(bar({ words: "Noch offen: Vorbesitzer als Zahl." }));
    expect(screen.getByText("Noch offen: Vorbesitzer als Zahl.")).toBeInTheDocument();
    expect(screen.queryByText("Alles da.")).not.toBeInTheDocument();
  });
});
