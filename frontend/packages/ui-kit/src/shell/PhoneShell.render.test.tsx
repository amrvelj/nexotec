// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PhoneShell } from "./PhoneShell";

describe("PhoneShell (KAN-814 part 4b)", () => {
  it("draws the title as the page heading, the content, and no sidebar", () => {
    render(
      <PhoneShell title="Meine Arbeiten">
        <p>Inhalt</p>
      </PhoneShell>
    );
    expect(screen.getByRole("heading", { level: 1, name: "Meine Arbeiten" })).toBeInTheDocument();
    expect(screen.getByText("Inhalt")).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull(); // no back control unless asked for
  });

  it("names the back control with the app's label and calls it", async () => {
    const onClick = vi.fn();
    render(
      <PhoneShell title="VD 498605 · Service" back={{ label: "Zurück", onClick }} actions={<button>Menü</button>}>
        <p>Inhalt</p>
      </PhoneShell>
    );
    await userEvent.click(screen.getByRole("button", { name: "Zurück" }));
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Menü" })).toBeInTheDocument();
  });

  it("draws the notice slot between the header and the content (ADR-084)", () => {
    render(
      <PhoneShell title="Meine Arbeiten" notice={<div role="status">Support-Sitzung läuft</div>}>
        <p>Inhalt</p>
      </PhoneShell>
    );
    const notice = screen.getByRole("status");
    expect(notice).toHaveTextContent("Support-Sitzung läuft");
    expect(notice.compareDocumentPosition(screen.getByText("Inhalt")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1 })).toHaveAttribute("title", "Meine Arbeiten");
  });
});
