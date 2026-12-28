// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { ChfInput } from "./ChfInput";
import { NumberInput, NumberRefusalText, type NumberInputProps, type NumberRefusal } from "./NumberInput";
import { readPastedFigure } from "./pastedFigure";
import { InlineEditField } from "../detail/InlineEditField";
import { chfEditor } from "../test/chfEditor";
import { testTheme } from "../test/testTheme";

// KAN-1718: a pasted «0,5» became 5 and «12,500» twelve thousand five hundred, while the same text typed is
// 0.5 and 12.5. Which notation reads as what: `pastedFigure.test.ts`. Here: what the fields do with it.
// The browser's own clipboard and drag: the app's `e2e-layout/pastedAmount.layout.ts`.

const say = (refusal: NumberRefusal) =>
  refusal.reason === "twoReadings" ? `${refusal.text}: ${refusal.asDecimal} ou ${refusal.asThousands}` : `refusé: ${refusal.reason}`;

function setup(kind: "chf" | "number", initial: number | string = "", props: Partial<NumberInputProps> = {}) {
  const onChange = vi.fn();
  let bring: (figure: number | string) => void = () => {};
  function Held() {
    const [value, setValue] = useState<number | string>(initial);
    bring = setValue;
    const shared = {
      label: "Montant",
      value,
      onChange: (next: number | string) => {
        setValue(next);
        onChange(next);
      },
    };
    return kind === "chf" ? <ChfInput {...shared} error={props.error} onKeyDown={props.onKeyDown} /> : <NumberInput {...props} {...shared} />;
  }
  render(
    <MantineProvider theme={testTheme}>
      <NumberRefusalText say={say}>
        <Held />
        <button type="button">elsewhere</button>
      </NumberRefusalText>
    </MantineProvider>,
  );
  const input = screen.getByLabelText("Montant") as HTMLInputElement;
  const user = userEvent.setup();
  /** As a user replaces what stands there: the whole text selected, then the paste. */
  const paste = async (text: string) => {
    await user.click(input);
    input.select();
    await user.paste(text);
  };
  return { user, input, onChange, paste, bring: (figure: number | string) => act(() => bring(figure)) };
}

describe("a pasted amount (KAN-1718)", () => {
  it.each([
    ["0,5", "CHF 0.5", 0.5],
    ["12'500.00", "CHF 12'500", 12500],
    ["12’500.–", "CHF 12'500", 12500],
    ["CHF 12'500.00", "CHF 12'500", 12500],
    ["Fr. 12'500.–", "CHF 12'500", 12500],
    ["1.234,50", "CHF 1'234.5", 1234.5],
    ["1,234.50", "CHF 1'234.5", 1234.5],
    ["1 234,50", "CHF 1'234.5", 1234.5],
    ["12500", "CHF 12'500", 12500],
    ["-0,5", "-CHF 0.5", -0.5],
  ])("«%s» in an empty field and over another amount shows %s", async (text, shown, figure) => {
    for (const before of ["", 6500]) {
      const { input, onChange, paste } = setup("chf", before);
      await paste(text);
      expect(input.value).toBe(shown);
      expect(onChange).toHaveBeenLastCalledWith(figure);
      expect(screen.queryByRole("alert")).toBeNull();
      cleanup();
    }
  });

  it("the caret stands behind the amount, so a digit typed next continues it", async () => {
    const { user, input, paste } = setup("chf", 6500);
    await paste("12,5");
    await user.keyboard("5");
    expect(input.value).toBe("CHF 12.55");
  });

  it("«12,500» is refused in words: the field keeps its amount and tells the form nothing", async () => {
    const { input, onChange, paste } = setup("chf", 6500);
    await paste("12,500");
    expect(screen.getByRole("alert")).toHaveTextContent("12,500: 12.5 ou 12500");
    expect(input.value).toBe("CHF 6'500");
    expect(input).toHaveAttribute("data-refused-entry");
    expect(input).toBeInvalid();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("a figure typed, pasted or brought from outside ends the refusal", async () => {
    const { user, input, paste, bring } = setup("chf", 6500);
    await paste("12,500");
    await user.keyboard("7");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(input).not.toHaveAttribute("data-refused-entry");

    await paste("1,234");
    expect(screen.getByRole("alert")).toBeInTheDocument();
    await paste("1234,5");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(input.value).toBe("CHF 1'234.5");

    await paste("1,234");
    bring(80000);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("the refusal stands before the form's own error, which comes back after it", async () => {
    const { user, paste } = setup("chf", 6500, { error: "obligatoire" });
    await paste("12,500");
    expect(screen.queryByText("obligatoire")).toBeNull();
    await user.keyboard("7");
    expect(screen.getByText("obligatoire")).toBeInTheDocument();
  });

  it("Enter in the refused field submits nothing", async () => {
    const onKeyDown = vi.fn();
    const { user, paste } = setup("chf", 6500, { onKeyDown });
    await paste("12,500");
    onKeyDown.mockClear();
    await user.keyboard("{Enter}");
    expect(onKeyDown).not.toHaveBeenCalled();
    await user.keyboard("7{Enter}");
    expect(onKeyDown).toHaveBeenCalled();
  });
});

describe("a pasted text beside what the field already holds (KAN-1718)", () => {
  const at = async (text: string, caret: number, before: number, kind: "chf" | "number" = "chf") => {
    const held = setup(kind, before, kind === "number" ? { thousandSeparator: "'" } : {});
    await held.user.click(held.input);
    held.input.setSelectionRange(caret, caret);
    await held.user.paste(text);
    return held;
  };

  it("goes in at the caret, as if typed there", async () => {
    expect((await at(",5", 6, 12)).input.value).toBe("CHF 12.5"); // CHF 12|
  });

  it("is read together with the field's figure: «12» and «,500» allow two", async () => {
    const { input } = await at(",500", 6, 12);
    expect(screen.getByRole("alert")).toHaveTextContent("12,500: 12.5 ou 12500");
    expect(input.value).toBe("CHF 12");
  });

  it("the field's own point stays the decimal point", async () => {
    expect((await at("2'000", 5, 1.5)).input.value).toBe("CHF 12'000.5"); // CHF 1|.5
  });

  it("a second decimal sign is refused, never dropped", async () => {
    const { input } = await at("0,5", 5, 1.5);
    expect(screen.getByRole("alert")).toHaveTextContent("refusé: noFigure");
    expect(input.value).toBe("CHF 1.5");
  });

  it("digits alone go in as typed ones", async () => {
    expect((await at("34", 2, 12.5, "number")).input.value).toBe("1'234.5"); // 12|.5
  });

  // «12,500» behind a 6500 that was not selected read 650'012.50: the figure before it left the comma
  // one reading only. Seen in Chromium.
  it("a text that allows two figures is refused beside other digits as well", async () => {
    const { input, onChange } = await at("12,500", 8, 6500); // CHF 6500|
    expect(screen.getByRole("alert")).toHaveTextContent("12,500: 12.5 ou 12500");
    expect(input.value).toBe("CHF 6'500");
    expect(onChange).not.toHaveBeenCalled();
  });

  it.each(["12,500", "12.500", "1,234", "-1.234", "0,5", "0,500", "12,50", "1.234,50", "1,234.50", "1'234.50", "1 234,5", "1.234.567", "12'500", "12'500.–", "CHF 500.00"])(
    "«%s» at any place of a figure is refused, or goes in as the figure it is alone",
    async (text) => {
      const alone = readPastedFigure(text, ["CHF"]);
      for (const own of ["6", "65", "650", "6500", "6500.5"]) {
        for (let caret = 0; caret <= own.length; caret++) {
          const { user, input } = setup("number", own, { prefix: "CHF " });
          await user.click(input);
          input.setSelectionRange(4 + caret, 4 + caret);
          await user.paste(text);
          const place = `${own.slice(0, caret)}|${own.slice(caret)}`;
          const shown = Number(input.value.replace("CHF ", ""));
          if (screen.queryByRole("alert")) expect(shown, place).toBe(Number(own));
          else expect(shown, place).toBe("figure" in alone ? Number(own.slice(0, caret) + alone.figure + own.slice(caret)) : "refused");
          cleanup();
        }
      }
    },
  );
});

describe("a pasted figure in a plain number field (KAN-1718)", () => {
  it("«0,5» is 0.5, «12,500» is refused", async () => {
    const { input, onChange, paste } = setup("number", 3);
    await paste("0,5");
    expect(input.value).toBe("0.5");
    expect(onChange).toHaveBeenLastCalledWith(0.5);
    await paste("12,500");
    expect(screen.getByRole("alert")).toHaveTextContent("12,500: 12.5 ou 12500");
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("the field's own sign may come along, another one may not", async () => {
    const { input, paste } = setup("number", "", { suffix: " %" });
    await paste("8,1 %");
    expect(input.value).toBe("8.1 %");
    await paste("CHF 500");
    expect(screen.getByRole("alert")).toHaveTextContent("refusé: noFigure");
    expect(input.value).toBe("8.1 %");
  });

  it("a unit the field names beside itself may come along", async () => {
    const { input, paste } = setup("number", "", { pasteUnits: ["km"] });
    await paste("15'000 km");
    expect(input.value).toBe("15000");
  });

  it("a field that takes nothing below zero shows the minus and refuses it, never drops it", async () => {
    const { user, input, paste } = setup("number", 3, { min: 0 });
    await paste("-5");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("refusé: outside");
    expect(input.value).toBe("-5");
    expect(input).toHaveAttribute("data-refused-entry");
  });

  it.each([{ decimalScale: 0 }, { allowDecimal: false }])("a field without decimals (%o) refuses a fraction, and takes «5,00»", async (props) => {
    const { input, onChange, paste } = setup("number", 3, props);
    await paste("0,5");
    expect(screen.getByRole("alert")).toHaveTextContent("refusé: fraction");
    expect(onChange).not.toHaveBeenCalled();
    await paste("5,00");
    expect(input.value).toBe("5");
  });

  it("a figure finer than the field is refused, not cut; zeros behind it are no figure", async () => {
    const { input, onChange, paste } = setup("number", 3, { decimalScale: 2 });
    await paste("0.125");
    expect(screen.getByRole("alert")).toHaveTextContent("refusé: tooFine");
    expect(input.value).toBe("3");
    expect(onChange).not.toHaveBeenCalled();
    await paste("0,500");
    expect(onChange).toHaveBeenLastCalledWith(0.5);
  });

  it("without the app's words it is still marked, never silent", async () => {
    render(
      <MantineProvider theme={testTheme}>
        <NumberInput label="Nu" value={3} onChange={() => {}} />
      </MantineProvider>,
    );
    const user = userEvent.setup();
    await user.click(screen.getByLabelText("Nu"));
    await user.paste("12,500 kg");
    expect(screen.getByLabelText("Nu")).toBeInvalid();
  });
});

describe("a refused paste in an inline editor (KAN-1718)", () => {
  it("Enter and leaving the field keep the editor open with its sentence; the next amount saves", async () => {
    const user = userEvent.setup();
    const onSave = vi.fn(async (_raw: string) => {});
    render(
      <MantineProvider theme={testTheme}>
        <NumberRefusalText say={say}>
          <InlineEditField value="affiché" editLabel="Modifier" emptyLabel="vide" editValue="42500.00" onSave={onSave} describeError={() => "refusé"} renderEditor={chfEditor()} />
          <button type="button">elsewhere</button>
        </NumberRefusalText>
      </MantineProvider>,
    );
    await user.click(screen.getByText("affiché"));
    const input = screen.getByRole("textbox") as HTMLInputElement;
    input.select();
    await user.paste("12,500");
    await user.keyboard("{Enter}");
    await user.click(screen.getByRole("button", { name: "elsewhere" }));
    expect(screen.getByRole("alert")).toHaveTextContent("12,500: 12.5 ou 12500");
    expect(onSave).not.toHaveBeenCalled();

    await user.click(input);
    input.select();
    await user.paste("12'500.–");
    await user.keyboard("{Enter}");
    expect(onSave).toHaveBeenCalledExactlyOnceWith("12500");
  });
});
