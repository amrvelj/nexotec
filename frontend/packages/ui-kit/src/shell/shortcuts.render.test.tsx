// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MantineProvider, Modal, TextInput } from "@mantine/core";
import { Pencil } from "lucide-react";
import { ActionBar } from "../datagrid/ActionBar";
import { RowMenu } from "../components/RowMenu";
import { PrimaryActionButton } from "../components/PrimaryActionButton";
import { DetailHeader } from "../detail/DetailHeader";
import { testTheme } from "../test/testTheme";
import { handleShortcutKey } from "./shortcuts";
import { ShortcutSheet } from "./ShortcutSheet";

// KAN-946 (3): on staging ⌘K and «[» worked, while «/» (the screen's search), «?» (the sheet),
// «N» (the primary action) and «E» (edit) did nothing: the shell answered «[» only. AppShell now
// hands every keydown to `handleShortcutKey`; these tests drive it the same way, through a window
// listener, against the kit's own marks (ActionBar's search, PrimaryActionButton, DetailHeader's
// primary, the row menu's edit group).

const toggleSidebar = vi.fn();
const showSheet = vi.fn();
const listener = (event: KeyboardEvent) =>
  handleShortcutKey(event, { onToggleSidebar: toggleSidebar, onShowSheet: showSheet });

beforeEach(() => window.addEventListener("keydown", listener));
afterEach(() => {
  window.removeEventListener("keydown", listener);
  toggleSidebar.mockReset();
  showSheet.mockReset();
  cleanup();
});

const actionBarLabels = {
  density: { compact: "Kompakt", default: "Standard", comfortable: "Komfortabel" },
  densityTooltip: (label: string) => label,
  densityAriaLabel: "Dichte",
  refresh: "Aktualisieren",
};

function ListScreen({ onNew, onEdit }: { onNew: () => void; onEdit: () => void }) {
  return (
    <MantineProvider theme={testTheme}>
      <PrimaryActionButton onClick={onNew}>Neuer Kontakt</PrimaryActionButton>
      <ActionBar
        searchValue=""
        onSearchChange={() => {}}
        searchPlaceholder="Kontakte suchen"
        density="default"
        onDensityChange={() => {}}
        onRefresh={() => {}}
        labels={actionBarLabels}
      />
      <div role="row">
        <span role="gridcell" tabIndex={0}>
          K-000002
        </span>
        <RowMenu ariaLabel="Aktionen" groups={{ edit: [{ label: "Bearbeiten", icon: <Pencil />, onClick: onEdit, shortcut: "edit" }] }} />
      </div>
      <TextInput label="Notiz" />
    </MantineProvider>
  );
}

describe("the global shortcuts (§ Keyboard)", () => {
  it("«/» focuses the screen's search and is not typed into it", () => {
    render(<ListScreen onNew={() => {}} onEdit={() => {}} />);
    const typed = fireEvent.keyDown(document.body, { key: "/" });
    expect(document.activeElement).toBe(screen.getByPlaceholderText("Kontakte suchen"));
    expect(typed).toBe(false); // default prevented
  });

  it("«N» triggers the screen's primary action, which carries the Plus icon", () => {
    const onNew = vi.fn();
    render(<ListScreen onNew={onNew} onEdit={() => {}} />);
    fireEvent.keyDown(document.body, { key: "n" });
    expect(onNew).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: "Neuer Kontakt" }).querySelector("svg.lucide-plus")).not.toBeNull();
  });

  // The review of KAN-946: a record header's filled action is a business step (on a contract it
  // confirms the sale). A single key does not fire it — only a «New …» PrimaryActionButton answers N.
  it("«N» leaves a record header's primary action alone", () => {
    const onPrimary = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <DetailHeader
          entityMark="V"
          title="Vertrag C-000002"
          businessKey="C-000002"
          primaryAction={{ label: "Vertrag bestätigen", onClick: onPrimary }}
          labels={{ moreActions: "Weitere Aktionen" }}
        />
      </MantineProvider>
    );
    fireEvent.keyDown(document.body, { key: "N" });
    expect(onPrimary).not.toHaveBeenCalled();
  });

  it("«E» runs the focused row's edit action", () => {
    const onEdit = vi.fn();
    render(<ListScreen onNew={() => {}} onEdit={onEdit} />);
    const cell = screen.getByText("K-000002");
    cell.focus();
    fireEvent.keyDown(cell, { key: "e" });
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("«E» on a record with no row focused runs its header overflow's edit action", () => {
    const onEdit = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <DetailHeader
          entityMark="K"
          title="Erika Muster"
          businessKey="K-000002"
          overflowActions={{ edit: [{ label: "Bearbeiten", icon: <Pencil />, onClick: onEdit, shortcut: "edit" }] }}
          labels={{ moreActions: "Weitere Aktionen" }}
        />
      </MantineProvider>
    );
    fireEvent.keyDown(document.body, { key: "e" });
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  it("«E» skips a disabled edit action", () => {
    const onEdit = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <div role="row">
          <button type="button">K-000002</button>
          <RowMenu
            ariaLabel="Aktionen"
            groups={{
              edit: [
                { label: "Bearbeiten", icon: <Pencil />, onClick: onEdit, disabled: true, disabledReason: "Gesperrt", shortcut: "edit" },
              ],
            }}
          />
        </div>
      </MantineProvider>
    );
    const cell = screen.getByRole("button", { name: "K-000002" });
    cell.focus();
    fireEvent.keyDown(cell, { key: "e" });
    expect(onEdit).not.toHaveBeenCalled();
  });

  // The review of KAN-946: the `edit` group also holds changes («Übernehmen», «Aktivieren»); E runs
  // only an action marked as the entity's edit.
  it("«E» never runs an edit-group action that is not marked as the edit", () => {
    const onTakeOver = vi.fn();
    render(
      <MantineProvider theme={testTheme}>
        <div role="row">
          <button type="button">O-000021</button>
          <RowMenu ariaLabel="Aktionen" groups={{ edit: [{ label: "Übernehmen", icon: <Pencil />, onClick: onTakeOver }] }} />
        </div>
      </MantineProvider>
    );
    const cell = screen.getByRole("button", { name: "O-000021" });
    cell.focus();
    fireEvent.keyDown(cell, { key: "e" });
    expect(onTakeOver).not.toHaveBeenCalled();
  });

  it("«?» opens the sheet, «[» toggles the sidebar", () => {
    render(<ListScreen onNew={() => {}} onEdit={() => {}} />);
    fireEvent.keyDown(document.body, { key: "?" });
    fireEvent.keyDown(document.body, { key: "[" });
    expect(showSheet).toHaveBeenCalledTimes(1);
    expect(toggleSidebar).toHaveBeenCalledTimes(1);
  });

  it("single letters are suppressed while typing, with a modifier, and behind an open dialog", () => {
    const onNew = vi.fn();
    const onEdit = vi.fn();
    const { rerender } = render(<ListScreen onNew={onNew} onEdit={onEdit} />);
    const note = screen.getByLabelText("Notiz");
    note.focus();
    fireEvent.keyDown(note, { key: "n" });
    fireEvent.keyDown(note, { key: "/" });
    fireEvent.keyDown(document.body, { key: "n", ctrlKey: true });
    expect(onNew).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(note);

    rerender(
      <MantineProvider theme={testTheme}>
        <ListScreen onNew={onNew} onEdit={onEdit} />
        <Modal opened onClose={() => {}} title="Neuer Auftrag" transitionProps={{ duration: 0 }}>
          <button type="button">OK</button>
        </Modal>
      </MantineProvider>
    );
    fireEvent.keyDown(screen.getByRole("button", { name: "OK" }), { key: "n" });
    expect(onNew).not.toHaveBeenCalled();
  });
});

describe("the shortcut sheet", () => {
  it("lists the app's rows", () => {
    render(
      <MantineProvider theme={testTheme}>
        <ShortcutSheet
          opened
          onClose={() => {}}
          labels={{
            title: "Tastenkürzel",
            keyColumn: "Taste",
            actionColumn: "Wirkung",
            rows: [
              { keys: ["/"], action: "In die Suche dieser Ansicht springen" },
              { keys: ["N"], action: "Hauptaktion der Ansicht ausführen" },
            ],
          }}
        />
      </MantineProvider>
    );
    expect(screen.getByRole("dialog", { name: "Tastenkürzel" })).toBeTruthy();
    expect(screen.getByText("Hauptaktion der Ansicht ausführen")).toBeTruthy();
  });
});
