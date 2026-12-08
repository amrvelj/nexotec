// @vitest-environment jsdom
import { useEffect, useRef, useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Button, Group, MantineProvider, Modal, TextInput } from "@mantine/core";
import { OverlayProvider, useOverlay } from "./Overlay";
import { DialogInitialFocus } from "./DialogInitialFocus";
import { Picker } from "../components/Picker";
import { testTheme } from "../test/testTheme";

// KAN-946 (2): a dialog or an overlay layer opens on its first field — never on its close button,
// never on a field some other component focused on mount. The close button stays reachable.

afterEach(cleanup);

function OpenModal({ children, withListener = true }: { children: React.ReactNode; withListener?: boolean }) {
  const [opened, setOpened] = useState(false);
  return (
    <MantineProvider theme={testTheme}>
      {withListener && <DialogInitialFocus />}
      <button type="button" onClick={() => setOpened(true)}>
        open
      </button>
      <Modal opened={opened} onClose={() => setOpened(false)} title="Dialog" closeButtonProps={{ "aria-label": "Schliessen" }}>
        {children}
      </Modal>
    </MantineProvider>
  );
}

describe("a Mantine dialog opens on its first field (DialogInitialFocus)", () => {
  it("skips the close button and a hint icon beside the label", async () => {
    const user = userEvent.setup();
    render(
      <OpenModal>
        <span tabIndex={0} aria-label="Hinweis" />
        <TextInput label="Name" />
      </OpenModal>,
    );
    await user.click(screen.getByRole("button", { name: "open" }));
    const field = screen.getByRole("textbox", { name: "Name" });
    await waitFor(() => expect(document.activeElement).toBe(field));
  });

  it("opens a confirmation without a field on its first button", async () => {
    const user = userEvent.setup();
    render(
      <OpenModal>
        <Group>
          <Button variant="default">Abbrechen</Button>
          <Button>Löschen</Button>
        </Group>
      </OpenModal>,
    );
    await user.click(screen.getByRole("button", { name: "open" }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "Abbrechen" })));
  });

  it("leaves a dialog's own data-autofocus field alone", async () => {
    const user = userEvent.setup();
    render(
      <OpenModal>
        <TextInput label="Erstes" />
        <TextInput label="Gewählt" data-autofocus />
      </OpenModal>,
    );
    await user.click(screen.getByRole("button", { name: "open" }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Gewählt" })));
  });

  it("puts a Picker's search first, without the app's listener (the Picker marks it)", async () => {
    const user = userEvent.setup();
    render(
      <OpenModal withListener={false}>
        <Picker rows={[]} query="" onQueryChange={() => {}} onSelect={() => {}} inputLabel="Kontakt suchen" emptyLabel="–" />
      </OpenModal>,
    );
    await user.click(screen.getByRole("button", { name: "open" }));
    const search = screen.getByRole("textbox", { name: "Kontakt suchen" });
    await waitFor(() => expect(document.activeElement).toBe(search));
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(document.activeElement).toBe(search);
  });

  it("keeps the close button reachable by Shift+Tab", async () => {
    const user = userEvent.setup();
    render(
      <OpenModal>
        <TextInput label="Name" />
      </OpenModal>,
    );
    await user.click(screen.getByRole("button", { name: "open" }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Name" })));
    await user.tab({ shift: true });
    const close = screen.getByRole("button", { name: "Schliessen" });
    expect(document.activeElement).toBe(close);
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(document.activeElement).toBe(close);
  });
});

/** Like the grid's Action Bar: focuses its search on mount. */
function SelfFocusingSearch() {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return <input ref={ref} aria-label="Katalog suchen" />;
}

function Host({ content }: { content: React.ReactNode }) {
  const overlay = useOverlay();
  return (
    <button type="button" onClick={() => overlay.push({ key: "layer", content })}>
      open layer
    </button>
  );
}

function renderOverlay(content: React.ReactNode) {
  render(
    <MantineProvider theme={testTheme}>
      <OverlayProvider closeLabel="Schliessen">
        <Host content={content} />
      </OverlayProvider>
    </MantineProvider>,
  );
}

describe("an overlay layer opens on its first field (OverlayProvider)", () => {
  it("honours data-autofocus over a field that focused itself on mount", async () => {
    const user = userEvent.setup();
    renderOverlay(
      <div>
        <input type="radio" aria-label="Modus" />
        <input aria-label="Fahrzeug identifizieren" data-autofocus />
        <SelfFocusingSearch />
      </div>,
    );
    await user.click(screen.getByRole("button", { name: "open layer" }));
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Fahrzeug identifizieren" }));
  });

  it("moves the focus off the covered opener onto the layer's first field, past its close button", async () => {
    const user = userEvent.setup();
    renderOverlay(
      <div>
        <button type="button">Zurück</button>
        <input aria-label="Suche" />
      </div>,
    );
    await user.click(screen.getByRole("button", { name: "open layer" }));
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Suche" }));
  });

  it("keeps a focus the content placed itself when nothing is marked", async () => {
    const user = userEvent.setup();
    renderOverlay(
      <div>
        <input aria-label="Erstes" />
        <SelfFocusingSearch />
      </div>,
    );
    await user.click(screen.getByRole("button", { name: "open layer" }));
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Katalog suchen" }));
  });
});
