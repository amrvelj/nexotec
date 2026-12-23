// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { useState, type ReactElement } from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { OpenPointsBox, OpenPointsDone, OpenPointsNote, type OpenPoint } from "./OpenPointsBox";
import { testTheme } from "../test/testTheme";

// KAN-1265 PR 2: the open points at the top of a record's page. Labels in
// French: the kit ships no text of its own (KAN-364).

const POINTS: OpenPoint[] = [
  { id: "price", title: "Pas de prix de vente", description: "Sans prix, ni offre ni annonce.", action: { label: "Fixer le prix", onClick: vi.fn() } },
  { id: "photos", title: "Pas de photos", action: { label: "Ajouter des photos", onClick: vi.fn() } },
  { id: "listing", title: "Pas publié", content: <span>contenu propre</span> },
];

function Box({ initiallyOpen = true }: { initiallyOpen?: boolean }) {
  const [open, setOpen] = useState(initiallyOpen);
  return (
    <OpenPointsBox title="3 points ouverts" open={open} onToggle={() => setOpen(!open)} toggleLabel={open ? "Replier" : "Déplier"} points={POINTS} />
  );
}

const mount = (ui: ReactElement) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

describe("OpenPointsBox (KAN-1265 PR 2)", () => {
  it("shows each point with its step, the first filled and the others outline", () => {
    mount(<Box />);
    const box = screen.getByRole("region", { name: "3 points ouverts" });
    expect(within(box).getByText("Sans prix, ni offre ni annonce.")).toBeVisible();
    expect(within(box).getByText("contenu propre")).toBeVisible();
    expect(within(box).getByRole("button", { name: "Fixer le prix" })).toHaveAttribute("data-variant", "filled");
    expect(within(box).getByRole("button", { name: "Ajouter des photos" })).toHaveAttribute("data-variant", "outline");
    // A point without a step keeps its row, with no button.
    expect(box.querySelector('[data-open-point="listing"] button')).toBeNull();
  });

  it("fills the first step in the box, even when the first point has none (a role without its right)", () => {
    const points: OpenPoint[] = [
      { id: "bought", title: "Pas acheté" },
      { id: "photos", title: "Pas de photos", action: { label: "Ajouter des photos", onClick: vi.fn() } },
      { id: "listing", title: "Pas publié", action: { label: "Publier", onClick: vi.fn() } },
    ];
    mount(<OpenPointsBox title="3 points ouverts" open onToggle={vi.fn()} toggleLabel="Replier" points={points} />);
    expect(screen.getByRole("button", { name: "Ajouter des photos" })).toHaveAttribute("data-variant", "filled");
    expect(screen.getByRole("button", { name: "Publier" })).toHaveAttribute("data-variant", "outline");
  });

  it("with noFilledStep every step is outline, the box's and the done line's (KAN-1265 PR 3: a form open above)", () => {
    mount(
      <>
        <OpenPointsBox title="3 points ouverts" open onToggle={vi.fn()} toggleLabel="Replier" points={POINTS} noFilledStep />
        <OpenPointsDone text="Aucun point ouvert." action={{ label: "Créer une offre", onClick: vi.fn() }} noFilledStep />
      </>,
    );
    expect(screen.getByRole("button", { name: "Fixer le prix" })).toHaveAttribute("data-variant", "outline");
    expect(screen.getByRole("button", { name: "Ajouter des photos" })).toHaveAttribute("data-variant", "outline");
    expect(screen.getByRole("button", { name: "Créer une offre" })).toHaveAttribute("data-variant", "outline");
  });

  it("folds: the toggle says which way, the header names the points, the rows leave the accessibility tree", async () => {
    const user = userEvent.setup();
    mount(<Box />);
    const toggle = screen.getByRole("button", { name: "Replier" });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const rows = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    expect(rows).toBeVisible();
    expect(screen.queryByText("Pas de prix de vente · Pas de photos · Pas publié")).not.toBeInTheDocument();

    await user.click(toggle);
    expect(screen.getByRole("button", { name: "Déplier" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("Pas de prix de vente · Pas de photos · Pas publié")).toBeVisible();
    expect(rows).not.toBeVisible();
    expect(screen.queryByRole("button", { name: "Fixer le prix" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Déplier" }));
    expect(screen.getByRole("button", { name: "Fixer le prix" })).toBeVisible();
  });

  it("the done line carries its text and a filled step", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    mount(<OpenPointsDone text="Aucun point ouvert." action={{ label: "Créer une offre", onClick }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Aucun point ouvert.");
    const step = screen.getByRole("button", { name: "Créer une offre" });
    expect(step).toHaveAttribute("data-variant", "filled");
    await user.click(step);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("the note says its text, its link calls back, and it holds what the caller adds (KAN-1265 PR 6)", async () => {
    const user = userEvent.setup();
    const onClick = vi.fn();
    mount(
      <OpenPointsNote text="Ne sera pas publié (Pierre Keller, aujourd'hui)." link={{ label: "Annuler", onClick }}>
        <span>message propre</span>
      </OpenPointsNote>,
    );
    const note = screen.getByRole("status");
    expect(note).toHaveAttribute("data-open-points-note");
    expect(note).toHaveTextContent("Ne sera pas publié (Pierre Keller, aujourd'hui).");
    expect(within(note).getByText("message propre")).toBeVisible();
    await user.click(within(note).getByRole("button", { name: "Annuler" }));
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("the note without a link has no button", () => {
    mount(<OpenPointsNote text="Ne sera pas publié." />);
    expect(screen.getByRole("status")).toHaveTextContent("Ne sera pas publié.");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
