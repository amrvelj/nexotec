// @vitest-environment jsdom
import { useState } from "react";
import { MantineProvider } from "@mantine/core";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { InlineEditField } from "../detail/InlineEditField";
import { ChfInput } from "./ChfInput";
import { chfEditor } from "../test/chfEditor";
import { testTheme } from "../test/testTheme";
import { FormDialog } from "../components/FormDialog";
import { NumberInput, NumberRefusalText, type NumberInputProps, type NumberRefusal } from "./NumberInput";

// KAN-1714: a figure outside its field's bounds became the bound as the field was left, without a word:
// «0.5» months were 1, a negative price 0. It stays as typed, is refused at the field, and nothing is sent.

type Entry = number | string;
const SENTENCE = "entre 15 et 120 minutes";

const say = (refusal: NumberRefusal) => {
  if (refusal.reason !== "outside") return refusal.reason;
  const { min, max } = refusal;
  return min && max ? `entre ${min} et ${max}` : min ? `au moins ${min}` : `au plus ${max}`;
};

function open(field: (props: Pick<NumberInputProps, "value" | "onChange">) => React.ReactNode, initial: Entry = 30) {
  const sent = vi.fn<(entry: Entry) => void>();
  const changes = vi.fn<(entry: Entry) => void>();
  function Form() {
    const [entry, setEntry] = useState<Entry>(initial);
    return (
      <FormDialog opened title="Form" onClose={() => {}} submitLabel="Save" cancelLabel="Cancel" onSubmit={() => sent(entry)}>
        {field({
          value: entry,
          onChange: (next) => {
            changes(next);
            setEntry(next);
          },
        })}
        <button type="button">elsewhere</button>
      </FormDialog>
    );
  }
  render(
    <MantineProvider theme={testTheme}>
      <NumberRefusalText say={say}>
        <Form />
      </NumberRefusalText>
    </MantineProvider>,
  );
  return { user: userEvent.setup(), sent, changes, input: screen.getByRole("textbox"), save: screen.getByRole("button", { name: "Save" }) };
}
const minutes = () => open((props) => <NumberInput label="Minutes" min={15} max={120} suffix=" minutes" {...props} />);

describe("NumberInput — a figure outside its bounds (KAN-1714)", () => {
  it.each([
    ["5", "5 minutes"],
    ["500", "500 minutes"],
    ["-5", "-5 minutes"],
    ["007", "007 minutes"],
  ])("«%s» stays as typed, the sentence names the bounds, and Save sends nothing", async (typed, shown) => {
    const { user, input, save, sent } = minutes();
    await user.clear(input);
    await user.type(input, typed);
    expect(screen.queryByRole("alert")).toBeNull(); // not while it is typed
    await user.tab();
    expect(input).toHaveValue(shown);
    expect(await screen.findByRole("alert")).toHaveTextContent(SENTENCE);
    expect(input).toBeInvalid();

    await user.click(save);
    expect(sent).not.toHaveBeenCalled();
    expect(input).toHaveFocus();

    await user.clear(input);
    await user.type(input, "45");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.click(save);
    expect(sent).toHaveBeenCalledExactlyOnceWith(45);
  });

  it("Enter and ⌘↵ in the field submit nothing and say why", async () => {
    const { user, input, sent } = minutes();
    await user.clear(input);
    await user.type(input, "5{Enter}");
    expect(screen.getByRole("alert")).toHaveTextContent(SENTENCE);
    await user.type(input, "00");
    expect(screen.queryByRole("alert")).toBeNull();
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(screen.getByRole("alert")).toHaveTextContent(SENTENCE);
    expect(sent).not.toHaveBeenCalled();
  });

  it("a press on Save that leaves the focus in the field (a phone's) sends nothing and says why", async () => {
    const { user, input, save, sent } = minutes();
    await user.clear(input);
    await user.type(input, "5");
    fireEvent.click(save); // no blur
    expect(sent).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(SENTENCE);
  });

  it("the sentence waits until the press that left the field is over: it moves nothing under the pointer", async () => {
    const { user, input } = minutes();
    await user.clear(input);
    await user.type(input, "5");
    const elsewhere = screen.getByRole("button", { name: "elsewhere" });
    await user.pointer({ keys: "[MouseLeft>]", target: elsewhere });
    expect(input).not.toHaveFocus();
    expect(screen.queryByRole("alert")).toBeNull();
    await user.pointer({ keys: "[/MouseLeft]", target: elsewhere });
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("the bounds themselves are taken, and the arrows stop at them", async () => {
    const { user, input, save, sent } = minutes();
    await user.clear(input);
    await user.type(input, "120{ArrowUp}");
    expect(input).toHaveValue("120 minutes");
    await user.click(save);
    expect(sent).toHaveBeenCalledExactlyOnceWith(120);
  });

  it("a locked field says nothing of what it holds", async () => {
    const { user } = open((props) => <NumberInput label="Minutes" min={15} readOnly {...props} />, 5);
    await user.tab();
    await user.tab();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("an amount names its bound as an amount, and a negative one keeps its sign", async () => {
    const { user, input, save, sent } = open((props) => <ChfInput label="Prix" min={0} {...props} />);
    await user.clear(input);
    await user.type(input, "-5");
    await user.click(save);
    expect(await screen.findByRole("alert")).toHaveTextContent("au moins CHF 0.00");
    expect(input).toHaveValue("-CHF 5");
    expect(sent).not.toHaveBeenCalled();
  });

  it("without the app's words it is still marked, never silent", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider theme={testTheme}>
        <NumberInput label="A" min={0.01} max={9999.99} defaultValue={20000} />
      </MantineProvider>,
    );
    await user.tab();
    await user.tab();
    expect(screen.getByRole("textbox")).toBeInvalid();
    expect(screen.getByRole("textbox")).toHaveValue("20000");
  });
});

describe("NumberInput — what a left field holds", () => {
  it.each([
    ["0.", "0", 0],
    ["0.0", "0", 0],
    ["-0", "0", 0],
    ["007", "7", 7],
    ["0.5", "0.5", 0.5],
  ])("«%s» reads %s", async (typed, shown, figure) => {
    const { user, input, save, sent } = open((props) => <NumberInput label="Part" {...props} />);
    await user.clear(input);
    await user.type(input, typed);
    await user.click(save);
    expect(input).toHaveValue(shown);
    expect(sent).toHaveBeenCalledExactlyOnceWith(figure);
  });

  it("the caller's own decimal text is not changed by passing through the field", async () => {
    const { user, input, changes } = open((props) => <NumberInput label="Part" min={0} {...props} />, "0.50");
    input.focus();
    await user.tab();
    expect(changes).not.toHaveBeenCalled();
  });
});

describe("an inline editor with bounds (KAN-1714)", () => {
  it.each([
    ["Enter", "{Enter}"],
    ["leaving the field", "{Tab}"],
  ])("%s saves no figure outside them: the editor stays open and says so", async (_how, key) => {
    const user = userEvent.setup();
    const onSave = vi.fn(async () => {});
    render(
      <MantineProvider theme={testTheme}>
        <NumberRefusalText say={say}>
          <InlineEditField
            value="CHF 100.00"
            editValue="100.00"
            emptyLabel="–"
            editLabel="Modifier la limite"
            describeError={() => "x"}
            renderEditor={chfEditor({ min: 0 })}
            onSave={onSave}
          />
          <button type="button">after</button>
        </NumberRefusalText>
      </MantineProvider>,
    );
    await user.click(screen.getByRole("button", { name: "Modifier la limite" }));
    const input = screen.getByRole("textbox");
    await user.clear(input);
    await user.type(input, `-5${key}`);
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("au moins CHF 0.00");

    await user.clear(input);
    await user.type(input, `50${key}`);
    expect(onSave).toHaveBeenCalledExactlyOnceWith("50");
  });
});
