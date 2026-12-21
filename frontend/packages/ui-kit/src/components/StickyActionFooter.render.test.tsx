// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider, NumberInput } from "@mantine/core";
import { StickyActionFooter } from "./StickyActionFooter";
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
        <StickyActionFooter missingLabel="Es fehlt noch: Kontakt" primaryAction={<button type="button">Speichern</button>} />
      </MantineProvider>,
    );

    const footer = screen.getByRole("button", { name: "Speichern" }).closest("[data-process-bar]") as HTMLElement;
    expect(footer.style.position).toBe("sticky");
    expect(footer.style.bottom).toBe("0px");
    expect(footer.style.zIndex).toBe(String(zIndex.stickyBar));
    expect(zIndex.stickyBar).toBeGreaterThan(0);
  });
});

// KAN-368 (ADR-061) — a disabled primary action says why on hover, as
// DetailHeader's disabled actions do; without a reason nothing wraps it.
describe("StickyActionFooter — a disabled primary action says why (KAN-368)", () => {
  it("shows the reason when the disabled action is hovered", async () => {
    render(
      <MantineProvider theme={testTheme}>
        <StickyActionFooter
          primaryAction={<button type="button" disabled>Weiter</button>}
          primaryDisabledReason="Änderungen werden noch gespeichert."
        />
      </MantineProvider>,
    );

    await userEvent.hover(screen.getByRole("button", { name: "Weiter" }).parentElement as HTMLElement);

    expect(await screen.findByText("Änderungen werden noch gespeichert.")).toBeInTheDocument();
  });

  it("keeps the same action element while the reason comes and goes", () => {
    const footer = (reason: string | null) => (
      <MantineProvider theme={testTheme}>
        <StickyActionFooter primaryAction={<button type="button" disabled={!!reason}>Weiter</button>} primaryDisabledReason={reason} />
      </MantineProvider>
    );
    const { rerender } = render(footer("Änderungen werden noch gespeichert."));
    const before = screen.getByRole("button", { name: "Weiter" });

    rerender(footer(null));

    expect(screen.getByRole("button", { name: "Weiter" })).toBe(before);
    expect(before).toBeEnabled();
  });

  it("renders the action unwrapped when the caller passes no reason", () => {
    render(
      <MantineProvider theme={testTheme}>
        <StickyActionFooter primaryAction={<button type="button">Weiter</button>} />
      </MantineProvider>,
    );

    // No tooltip wrapper: the action sits directly in the bar's actions group.
    expect(screen.getByRole("button", { name: "Weiter" }).parentElement).toHaveAttribute("data-process-actions");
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
          missingLabel={ready ? null : "Es fehlt noch: Kunde"}
          nextAction={{ label: "Weiter", onClick: onNext }}
          mainAction={{ label: "Offerte erstellen", ready, onClick, onNotReady }}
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
          missingLabel="Noch offen: Kunde"
          missingLabelPressed="Es fehlt noch: Kunde"
          mainAction={{ label: "Offerte erstellen", ready: false, onClick: () => {}, onNotReady: () => {} }}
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
    expect(processBar.style.bottom).toBe("0px");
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
