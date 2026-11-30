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
});
