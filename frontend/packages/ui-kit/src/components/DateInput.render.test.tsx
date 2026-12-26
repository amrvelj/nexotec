// @vitest-environment jsdom
import { useEffect, useState, type ReactNode } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider, Modal } from "@mantine/core";
import { DateInput, type DateInputProps } from "./DateInput";
import { TimeInput } from "./TimeInput";
import { FormDialog } from "./FormDialog";
import { hasOpenEntry } from "./refusedEntry";
import { FoldableSection } from "../detail/FoldableSection";
import { InlineEditField } from "../detail/InlineEditField";
import { OverlayProvider, useOverlay } from "../shell/Overlay";
import { Wizard } from "../wizard/Wizard";
import { FR_DATE_INPUT_LABELS, FR_TIME_INPUT_LABELS } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1045: the kit's date and time field. A native `<input type="date">` or `type="time"` draws in
// the browser's language («12/25/2026», «08:08 PM»); this one always reads dd.MM.yyyy and HH:mm,
// hands the caller the same strings the native field did, and never passes on what it cannot read.

// The calendar is a file of its own, fetched on the first open (`DateInput.calendarUnavailable` covers a
// fetch that fails). Loaded here first, so no test waits for a busy machine to read it.
beforeAll(() => import("./DateCalendar"));

const labels = FR_DATE_INPUT_LABELS;
const wrap = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

function Field({ start = "", onChange, ...props }: { start?: string; onChange?: (value: string) => void } & Partial<Omit<DateInputProps, "onChange" | "value">>) {
  const [value, setValue] = useState(start);
  return (
    <>
      <DateInput
        label="Date"
        {...props}
        labels={labels}
        value={value}
        onChange={(next) => {
          onChange?.(next);
          setValue(next);
        }}
      />
      <output>{value}</output>
    </>
  );
}

const input = () => screen.getByLabelText<HTMLInputElement>("Date");
const openCalendar = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(screen.getByRole("button", { name: labels.openCalendar }));
  return screen.findByRole("dialog", { name: labels.calendar });
};
/** The calendar takes the focus once it is drawn. */
const focusIn = (calendar: HTMLElement) => waitFor(() => expect(calendar.contains(document.activeElement)).toBe(true));

describe("DateInput: typing", () => {
  it("shows the value as dd.MM.yyyy and is no native date field", () => {
    wrap(<Field start="2026-03-05" />);
    expect(input()).toHaveValue("05.03.2026");
    expect(input().type).toBe("text");
    expect(input()).toHaveAttribute("placeholder", "JJ.MM.AAAA");
  });

  it("hands the day on when the field is left, once, as YYYY-MM-DD — never while typing", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field onChange={onChange} />);
    await user.type(input(), "5.3.2026");
    expect(onChange).not.toHaveBeenCalled();
    await user.tab();
    await user.tab();
    expect(onChange.mock.calls).toEqual([["2026-03-05"]]);
    expect(input()).toHaveValue("05.03.2026");
  });

  it("hands the day on with Enter", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field onChange={onChange} />);
    await user.type(input(), "31.12.2026{Enter}");
    expect(onChange.mock.calls).toEqual([["2026-12-31"]]);
  });

  it.each([
    ["31122026", "2026-12-31"],
    ["31,12,2026", "2026-12-31"],
    ["31/12/2026", "2026-12-31"],
    ["31-12-2026", "2026-12-31"],
    [" 1. 2. 2026 ", "2026-02-01"],
    ["29.02.2028", "2028-02-29"],
  ])("reads «%s» as %s", async (typed, iso) => {
    const onChange = vi.fn();
    wrap(<Field onChange={onChange} />);
    fireEvent.change(input(), { target: { value: typed } });
    fireEvent.blur(input());
    expect(onChange.mock.calls).toEqual([[iso]]);
  });

  it.each(["31.02.2026", "29.02.2026", "12.2026", "5.3.26", "05.03.0026", "32.01.2026", "morgen", "05.03.20261"])(
    "refuses «%s» visibly, keeps what was typed and hands nothing on",
    (typed) => {
      const onChange = vi.fn();
      wrap(<Field start="2026-01-01" onChange={onChange} />);
      fireEvent.change(input(), { target: { value: typed } });
      expect(screen.queryByRole("alert")).toBeNull();
      fireEvent.blur(input());
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByRole("alert")).toHaveTextContent(labels.invalid);
      expect(input()).toHaveValue(typed);
      expect(input()).toHaveAttribute("aria-invalid", "true");
      expect(input()).toHaveAccessibleDescription(labels.invalid);
    },
  );

  it("drops the refusal as soon as the user types on, and takes the corrected day", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field onChange={onChange} />);
    await user.type(input(), "31.02.2026{Enter}");
    expect(screen.getByRole("alert")).toBeVisible();
    await user.type(input(), "{Backspace}");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.clear(input());
    await user.type(input(), "28.02.2026{Enter}");
    expect(onChange.mock.calls).toEqual([["2026-02-28"]]);
  });

  it("an emptied field hands on the empty string", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field start="2026-03-05" onChange={onChange} />);
    await user.clear(input());
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(input());
    expect(onChange.mock.calls).toEqual([[""]]);
    expect(input()).toHaveValue("");
  });

  it("leaving it untouched, or typing the same day again, hands nothing on", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field start="2026-03-05" onChange={onChange} />);
    fireEvent.focus(input());
    fireEvent.blur(input());
    await user.clear(input());
    await user.type(input(), "5.3.2026{Enter}");
    expect(onChange).not.toHaveBeenCalled();
    expect(input()).toHaveValue("05.03.2026");
  });

  it("a value set from outside replaces a half-typed text", () => {
    const { rerender } = wrap(<DateInput label="Date" labels={labels} value="2026-03-05" onChange={() => {}} />);
    fireEvent.change(input(), { target: { value: "31.02" } });
    rerender(
      <MantineProvider theme={testTheme}>
        <DateInput label="Date" labels={labels} value="2026-04-01" onChange={() => {}} />
      </MantineProvider>,
    );
    expect(input()).toHaveValue("01.04.2026");
  });

  it("shows the caller's own error, and its refusal before it", () => {
    wrap(<Field error="Obligatoire" />);
    expect(screen.getByText("Obligatoire")).toBeVisible();
    fireEvent.change(input(), { target: { value: "x" } });
    fireEvent.blur(input());
    expect(screen.queryByText("Obligatoire")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent(labels.invalid);
  });
});

describe("hasOpenEntry: a text the form does not have", () => {
  it.each([
    ["half typed", "16.04", true],
    ["a day the field has not handed on yet", "16.04.2022", true],
    ["a day there is not", "31.02.2022", true],
    ["emptied", "", true],
    ["the same day in other words", "15.3.2021", false],
  ])("%s («%s»)", (_, typed, open) => {
    wrap(<Field start="2021-03-15" />);
    expect(hasOpenEntry(document.body)).toBe(false);
    fireEvent.change(input(), { target: { value: typed } });
    expect(hasOpenEntry(document.body)).toBe(open);
  });

  it("is over once the day is handed on, and not while the text is refused", async () => {
    const user = userEvent.setup();
    wrap(<Field />);
    await user.type(input(), "31.02.2022{Enter}");
    expect(screen.getByRole("alert")).toBeVisible();
    expect(hasOpenEntry(document.body)).toBe(true);
    await user.clear(input());
    await user.type(input(), "28.02.2022{Enter}");
    expect(hasOpenEntry(document.body)).toBe(false);
    expect(hasOpenEntry(null)).toBe(false);
  });
});

describe("DateInput: the calendar", () => {
  it("opens on the value's month in the app's language, Monday first, and a pick is handed on", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field start="2026-03-05" onChange={onChange} />);
    const calendar = await openCalendar(user);
    expect(within(calendar).getByRole("button", { name: "mars 2026" })).toBeVisible();
    expect(within(calendar).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(["lu", "ma", "me", "je", "ve", "sa", "di"]);
    expect(within(calendar).getByRole("button", { name: "jeudi 5 mars 2026" })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(calendar).getByRole("button", { name: "mercredi 18 mars 2026" }));
    expect(onChange.mock.calls).toEqual([["2026-03-18"]]);
    expect(input()).toHaveValue("18.03.2026");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(input()).toHaveFocus();
  });

  it.each([
    ["de", "März 2026", "Mo", "Donnerstag, 5. März 2026"],
    ["it", "marzo 2026", "lu", "giovedì 5 marzo 2026"],
    ["en", "March 2026", "Mo", "Thursday 5 March 2026"],
  ] as const)("writes its months and days in %s", async (language, month, firstDay, day) => {
    const user = userEvent.setup();
    wrap(<DateInput label="Date" labels={{ ...labels, language }} value="2026-03-05" onChange={() => {}} />);
    const calendar = await openCalendar(user);
    expect(within(calendar).getByRole("button", { name: month })).toBeVisible();
    expect(within(calendar).getAllByRole("columnheader")[0]).toHaveTextContent(new RegExp(`^${firstDay}$`));
    expect(within(calendar).getByRole("button", { name: day })).toBeVisible();
  });

  it("is worked by the keyboard: ArrowDown opens it, the arrows move, Enter picks", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field start="2026-03-05" onChange={onChange} />);
    await user.click(input());
    await user.keyboard("{ArrowDown}");
    const calendar = await screen.findByRole("dialog", { name: labels.calendar });
    await waitFor(() => expect(within(calendar).getByRole("button", { name: "jeudi 5 mars 2026" })).toHaveFocus());
    await user.keyboard("{ArrowRight}{ArrowDown}{Enter}");
    expect(onChange.mock.calls).toEqual([["2026-03-13"]]);
    expect(input()).toHaveFocus();
  });

  it("starts on a day just typed", async () => {
    const user = userEvent.setup();
    wrap(<Field />);
    await user.type(input(), "24.12.2031{ArrowDown}");
    const calendar = await screen.findByRole("dialog", { name: labels.calendar });
    expect(within(calendar).getByRole("button", { name: "décembre 2031" })).toBeVisible();
  });

  it("keeps the focus inside on its way through years and months", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    wrap(<Field start="2026-03-05" onChange={onChange} />);
    const calendar = await openCalendar(user);
    await focusIn(calendar);
    act(() => within(calendar).getByRole("button", { name: "mars 2026" }).focus());
    await user.keyboard("{Enter}");
    await focusIn(calendar);
    await user.click(within(calendar).getByRole("button", { name: "2026" }));
    await focusIn(calendar);
    for (let decade = 0; decade < 3; decade += 1) {
      await user.click(within(calendar).getByRole("button", { name: labels.previousDecade }));
      await focusIn(calendar);
    }
    await user.click(within(calendar).getByRole("button", { name: "1998" }));
    await focusIn(calendar);
    await user.click(within(calendar).getByRole("button", { name: "juil." }));
    await focusIn(calendar);
    await user.click(within(calendar).getByRole("button", { name: "mardi 14 juillet 1998" }));
    expect(onChange.mock.calls).toEqual([["1998-07-14"]]);
  });

  it("offers no day before min or after max", async () => {
    const user = userEvent.setup();
    wrap(<Field start="2026-03-10" min="2026-03-05" max="2026-03-20" />);
    const calendar = await openCalendar(user);
    const day = (name: string) => within(calendar).getByRole("button", { name });
    expect(day("mercredi 4 mars 2026")).toBeDisabled();
    expect(day("jeudi 5 mars 2026")).toBeEnabled();
    expect(day("vendredi 20 mars 2026")).toBeEnabled();
    expect(day("samedi 21 mars 2026")).toBeDisabled();
    expect(day(labels.nextMonth)).toBeDisabled();
    expect(day(labels.previousMonth)).toBeDisabled();
  });

  it("an empty field whose max lies in the past opens on that month", async () => {
    const user = userEvent.setup();
    wrap(<Field max="2001-05-20" />);
    const calendar = await openCalendar(user);
    expect(within(calendar).getByRole("button", { name: "mai 2001" })).toBeVisible();
  });

  it("Escape closes the calendar and leaves the dialog around it open", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    wrap(
      <Modal opened onClose={onClose} title="Commande">
        <Field start="2026-03-05" />
      </Modal>,
    );
    const calendar = await openCalendar(user);
    await focusIn(calendar);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: labels.calendar })).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
    expect(input()).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("Escape closes the calendar and leaves the overlay around it open", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    function OpensOverlay() {
      const overlay = useOverlay();
      useEffect(() => {
        overlay.push({ key: "layer", content: <Field start="2026-03-05" />, onClose });
        // eslint-disable-next-line react-hooks/exhaustive-deps
      }, []);
      return null;
    }
    wrap(
      <OverlayProvider closeLabel="Fermer">
        <OpensOverlay />
      </OverlayProvider>,
    );
    const calendar = await openCalendar(user);
    await focusIn(calendar);
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: labels.calendar })).toBeNull());
    expect(onClose).not.toHaveBeenCalled();
  });

  it("a read-only or disabled field offers no calendar", () => {
    const { rerender } = wrap(<Field start="2026-03-05" readOnly />);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(
      <MantineProvider theme={testTheme}>
        <Field start="2026-03-05" disabled />
      </MantineProvider>,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(input()).toBeDisabled();
  });
});

describe("a refused entry is never sent as the old value or as empty", () => {
  it("FormDialog: the button and ⌘↵ go back to the field instead of submitting", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    wrap(
      <FormDialog opened onClose={() => {}} title="Commande" onSubmit={onSubmit} submitLabel="Enregistrer" cancelLabel="Annuler">
        <Field start="2026-01-01" />
        <input aria-label="Note" />
      </FormDialog>,
    );
    await user.clear(input());
    await user.type(input(), "31.02.2026");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(input()).toHaveFocus();
    await user.click(screen.getByLabelText("Note"));
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onSubmit).not.toHaveBeenCalled();
    expect(input()).toHaveFocus();
    await user.clear(input());
    await user.type(input(), "28.02.2026");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  // The browser sends a click only where the press and the release meet the same button: the sentence
  // is a new line above it (`e2e-layout/bookWorkFirstClick.layout.ts` shows it in a real browser).
  it("FormDialog: the sentence waits while the button is pressed, and comes with the focus once it is let go", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    wrap(
      <FormDialog opened onClose={() => {}} title="Commande" onSubmit={onSubmit} submitLabel="Enregistrer" cancelLabel="Annuler">
        <Field start="2026-01-01" />
      </FormDialog>,
    );
    const save = screen.getByRole("button", { name: "Enregistrer" });
    await user.clear(input());
    await user.type(input(), "31.02.2026");
    await user.pointer({ keys: "[MouseLeft>]", target: save });
    expect(input()).not.toHaveFocus();
    expect(input()).toHaveAttribute("data-refused-entry");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.pointer({ keys: "[/MouseLeft]", target: save });
    expect(await screen.findByRole("alert")).toHaveTextContent(labels.invalid);
    expect(input()).toHaveFocus();

    // It stands now: the next press takes it away as little as it moves the button.
    await user.pointer({ keys: "[MouseLeft>]", target: save });
    expect(input()).not.toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent(labels.invalid);
    await user.pointer({ keys: "[/MouseLeft]", target: save });
    expect(input()).toHaveFocus();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("a press that becomes a drag still brings the sentence; the keyboard brings it at once", async () => {
    const user = userEvent.setup();
    wrap(<><Field /><button type="button">Texte</button></>);
    await user.type(input(), "31.02.2026");
    await user.pointer({ keys: "[MouseLeft>]", target: screen.getByRole("button", { name: "Texte" }) });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.dragEnd(screen.getByRole("button", { name: "Texte" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(labels.invalid);

    await user.type(input(), "0");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.tab();
    expect(screen.getByRole("alert")).toHaveTextContent(labels.invalid);
  });

  it("FormDialog: a refused date in a section folded since is unfolded again", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    wrap(
      <FormDialog opened onClose={() => {}} title="Commande" onSubmit={onSubmit} submitLabel="Enregistrer" cancelLabel="Annuler">
        <FoldableSection title="Autres données">
          <Field />
        </FoldableSection>
      </FormDialog>,
    );
    await user.type(input(), "31.02.2026");
    await user.click(screen.getByRole("button", { name: "Autres données" }));
    expect(input()).not.toBeVisible();
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(input()).toBeVisible();
    expect(input()).toHaveFocus();
  });

  it("FormDialog: ⌘↵ from the field itself submits the day just typed", async () => {
    const user = userEvent.setup();
    const sent = vi.fn();
    function Dialog() {
      const [value, setValue] = useState("");
      return (
        <FormDialog opened onClose={() => {}} title="Commande" onSubmit={() => sent(value)} submitLabel="Enregistrer" cancelLabel="Annuler">
          <DateInput label="Date" labels={labels} value={value} onChange={setValue} />
        </FormDialog>
      );
    }
    wrap(<Dialog />);
    await user.type(input(), "28.02.2026{Meta>}{Enter}{/Meta}");
    expect(sent.mock.calls).toEqual([["2026-02-28"]]);
  });

  it("FormDialog with a form: Enter submits the day just typed, and nothing while it is refused", async () => {
    const user = userEvent.setup();
    const sent = vi.fn();
    function Dialog() {
      const [value, setValue] = useState("");
      return (
        <FormDialog opened onClose={() => {}} title="Commande" formId="order" onSubmit={() => {}} submitLabel="Enregistrer" cancelLabel="Annuler">
          <form
            id="order"
            onSubmit={(event) => {
              event.preventDefault();
              sent(value);
            }}
          >
            <DateInput label="Date" labels={labels} value={value} onChange={setValue} />
          </form>
        </FormDialog>
      );
    }
    wrap(<Dialog />);
    await user.type(input(), "31.02.2026{Enter}");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(sent).not.toHaveBeenCalled();
    await user.clear(input());
    await user.type(input(), "28.02.2026{Enter}");
    expect(sent.mock.calls).toEqual([["2026-02-28"]]);
  });

  it("Wizard: «Suivant» goes back to the field instead of advancing", async () => {
    const user = userEvent.setup();
    const onNext = vi.fn();
    wrap(
      <Wizard
        steps={[
          { id: "a", label: "A" },
          { id: "b", label: "B" },
        ]}
        activeIndex={0}
        onBack={() => {}}
        onNext={onNext}
        onCancel={() => {}}
        nextLabel="Suivant"
        submitLabel="Créer"
        backLabel="Retour"
        cancelLabel="Annuler"
      >
        <Field />
      </Wizard>,
    );
    await user.type(input(), "31.02.2026");
    await user.click(screen.getByRole("button", { name: "Suivant" }));
    expect(onNext).not.toHaveBeenCalled();
    expect(input()).toHaveFocus();
    await user.clear(input());
    await user.type(input(), "28.02.2026");
    await user.click(screen.getByRole("button", { name: "Suivant" }));
    expect(onNext).toHaveBeenCalledTimes(1);
  });

  it("InlineEditField: Enter and leaving save the day just typed; a refused one is not saved", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn(async (_raw: string) => {});
    wrap(
      <>
        <InlineEditField
          value="05.03.2026"
          editValue="2026-03-05"
          emptyLabel="Vide"
          editLabel="Modifier la date"
          onSave={onSave}
          describeError={() => "Refusé"}
          renderEditor={({ value, onChange, autoFocus, onKeyDown, onBlur }) => (
            <DateInput aria-label="Date" labels={labels} value={value} onChange={onChange} autoFocus={autoFocus} onKeyDown={onKeyDown} onBlur={onBlur} />
          )}
        />
        <button type="button">Ailleurs</button>
      </>,
    );
    const edit = () => user.click(screen.getByRole("button", { name: "Modifier la date" }));
    await edit();
    await user.clear(input());
    await user.type(input(), "31.02.2026{Enter}");
    await user.click(screen.getByRole("button", { name: "Ailleurs" }));
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(labels.invalid);

    await user.clear(input());
    await user.type(input(), "28.02.2026{Enter}");
    expect(onSave.mock.calls).toEqual([["2026-02-28"]]);

    await edit();
    await user.clear(input());
    await user.type(input(), "27.02.2026");
    await user.click(screen.getByRole("button", { name: "Ailleurs" }));
    expect(onSave.mock.calls).toEqual([["2026-02-28"], ["2026-02-27"]]);
  });

  it("InlineEditField: opening the calendar and picking keeps the editor open until the field is left", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn(async (_raw: string) => {});
    wrap(
      <>
        <InlineEditField
          value="05.03.2026"
          editValue="2026-03-05"
          emptyLabel="Vide"
          editLabel="Modifier la date"
          onSave={onSave}
          describeError={() => "Refusé"}
          renderEditor={({ value, onChange, autoFocus, onKeyDown, onBlur }) => (
            <DateInput aria-label="Date" labels={labels} value={value} onChange={onChange} autoFocus={autoFocus} onKeyDown={onKeyDown} onBlur={onBlur} />
          )}
        />
        <button type="button">Ailleurs</button>
      </>,
    );
    await user.click(screen.getByRole("button", { name: "Modifier la date" }));
    await user.tab();
    await user.keyboard("{Enter}");
    const calendar = await screen.findByRole("dialog", { name: labels.calendar });
    await focusIn(calendar);
    await user.click(within(calendar).getByRole("button", { name: "mercredi 18 mars 2026" }));
    expect(onSave).not.toHaveBeenCalled();
    expect(input()).toHaveValue("18.03.2026");
    await user.click(screen.getByRole("button", { name: "Ailleurs" }));
    expect(onSave.mock.calls).toEqual([["2026-03-18"]]);
  });
});

describe("TimeInput", () => {
  function Time({ start = "", onChange }: { start?: string; onChange?: (value: string) => void }) {
    const [value, setValue] = useState(start);
    return (
      <TimeInput
        label="Heure"
        labels={FR_TIME_INPUT_LABELS}
        value={value}
        onChange={(next) => {
          onChange?.(next);
          setValue(next);
        }}
      />
    );
  }
  const time = () => screen.getByLabelText<HTMLInputElement>("Heure");

  it("shows 24 hours, whatever the browser's language, and the server's seconds not at all", () => {
    wrap(<Time start="20:08:00" />);
    expect(time()).toHaveValue("20:08");
    expect(time().type).toBe("text");
  });

  it.each([
    ["8:05", "08:05"],
    ["805", "08:05"],
    ["2008", "20:08"],
    ["20.08", "20:08"],
    ["20,08", "20:08"],
    ["8h30", "08:30"],
    ["0:00", "00:00"],
    ["23:59", "23:59"],
  ])("reads «%s» as %s", (typed, value) => {
    const onChange = vi.fn();
    wrap(<Time onChange={onChange} />);
    fireEvent.change(time(), { target: { value: typed } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(time());
    expect(onChange.mock.calls).toEqual([[value]]);
    expect(time()).toHaveValue(value);
  });

  it.each(["24:00", "8", "8:5", "12:60", "8:05 PM", "99999"])("refuses «%s» visibly", (typed) => {
    const onChange = vi.fn();
    wrap(<Time start="07:00" onChange={onChange} />);
    fireEvent.change(time(), { target: { value: typed } });
    fireEvent.blur(time());
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(FR_TIME_INPUT_LABELS.invalid);
    expect(time()).toHaveValue(typed);
  });

  it("tells `onReadable` each time the text reads as a time, while it is typed", async () => {
    const user = userEvent.setup();
    const onReadable = vi.fn();
    function Form() {
      const [value, setValue] = useState("07:00");
      const take = (next: string) => {
        onReadable(next);
        setValue(next);
      };
      return <TimeInput label="Heure" labels={FR_TIME_INPUT_LABELS} value={value} onChange={setValue} onReadable={take} />;
    }
    wrap(<Form />);
    await user.clear(time());
    await user.type(time(), "16:0");
    expect(onReadable.mock.calls).toEqual([[""]]);
    await user.type(time(), "0");
    expect(onReadable.mock.calls).toEqual([[""], ["16:00"]]);
    expect(time()).toHaveValue("16:00");
  });

  it("can be emptied", () => {
    const onChange = vi.fn();
    wrap(<Time start="07:00" onChange={onChange} />);
    fireEvent.change(time(), { target: { value: "" } });
    fireEvent.blur(time());
    expect(onChange.mock.calls).toEqual([[""]]);
  });
});
