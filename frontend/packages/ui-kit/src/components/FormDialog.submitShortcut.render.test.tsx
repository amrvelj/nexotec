// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { FormDialog } from "./FormDialog";
import { testTheme } from "../test/testTheme";

// KAN-1101 (§ Keyboard): ⌘↵ in a form submits it — by the button's own path,
// once, and never while the button is disabled or a save is in flight.

const wrap = (ui: ReactNode) => render(<MantineProvider theme={testTheme}>{ui}</MantineProvider>);

describe("FormDialog ⌘↵", () => {
  it("submits a dialog without a form through onSubmit, with ⌘ and with Ctrl", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    wrap(
      <FormDialog opened onClose={() => {}} title="Edit" onSubmit={onSubmit} submitLabel="Save" cancelLabel="Cancel">
        <input aria-label="Name" />
      </FormDialog>,
    );
    await user.click(screen.getByLabelText("Name"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(onSubmit).toHaveBeenCalledTimes(1);
    await user.keyboard("{Control>}{Enter}{/Control}");
    expect(onSubmit).toHaveBeenCalledTimes(2);
  });

  it("submits a dialog's form through the form's own submit, exactly once", async () => {
    const user = userEvent.setup();
    const formSubmit = vi.fn();
    const onSubmit = vi.fn();
    wrap(
      <FormDialog opened onClose={() => {}} title="Edit" formId="f1" onSubmit={onSubmit} submitLabel="Save" cancelLabel="Cancel">
        <form
          id="f1"
          onSubmit={(event) => {
            event.preventDefault();
            formSubmit();
          }}
        >
          <textarea aria-label="Note" />
        </form>
      </FormDialog>,
    );
    await user.click(screen.getByLabelText("Note"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    expect(formSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it("does nothing while the submit is disabled or saving, and plain Enter is the field's", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const { rerender } = wrap(
      <FormDialog opened onClose={() => {}} title="Edit" onSubmit={onSubmit} submitLabel="Save" cancelLabel="Cancel" submitDisabled>
        <input aria-label="Name" />
      </FormDialog>,
    );
    await user.click(screen.getByLabelText("Name"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    rerender(
      <MantineProvider theme={testTheme}>
        <FormDialog opened onClose={() => {}} title="Edit" onSubmit={onSubmit} submitLabel="Save" cancelLabel="Cancel" submitting>
          <input aria-label="Name" />
        </FormDialog>
      </MantineProvider>,
    );
    await user.click(screen.getByLabelText("Name"));
    await user.keyboard("{Meta>}{Enter}{/Meta}");
    await user.keyboard("{Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
  });
});
