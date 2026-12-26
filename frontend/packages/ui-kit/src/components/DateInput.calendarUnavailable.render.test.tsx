// @vitest-environment jsdom
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { DateInput } from "./DateInput";
import { FR_DATE_INPUT_LABELS as labels } from "../test/frenchLabels";
import { testTheme } from "../test/testTheme";

// KAN-1045: the calendar is a file of its own, fetched when it is first opened. A file that cannot be
// fetched (offline, or a new version since the page was loaded) must not take the form down.
vi.mock("./DateCalendar", () => {
  throw new Error("Failed to fetch dynamically imported module");
});

it("says so when the calendar cannot be fetched, and the date can still be typed", async () => {
  const user = userEvent.setup();
  const onChange = vi.fn();
  function Field() {
    const [value, setValue] = useState("");
    return (
      <DateInput
        label="Date"
        labels={labels}
        value={value}
        onChange={(next) => {
          onChange(next);
          setValue(next);
        }}
      />
    );
  }
  render(
    <MantineProvider theme={testTheme}>
      <Field />
    </MantineProvider>,
  );
  await user.click(screen.getByRole("button", { name: labels.openCalendar }));
  expect(await screen.findByRole("alert")).toHaveTextContent(labels.calendarUnavailable);
  await user.type(screen.getByLabelText("Date"), "28.02.2026{Enter}");
  expect(onChange.mock.calls).toEqual([["2026-02-28"]]);
});
