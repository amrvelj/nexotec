// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { HISTORY_DATE_COLUMN_WIDTH, HistoryList, HistoryRow, OverviewCard } from "../index";
import { testTheme } from "../test/testTheme";

// KAN-1265 PR 7: the car page's «Verlauf» — each row the day in a fixed column, then what happened.

describe("HistoryRow (KAN-1265)", () => {
  it("puts the date in a fixed column and the text beside it, in a card", () => {
    render(
      <MantineProvider theme={testTheme}>
        <OverviewCard title="Verlauf">
          <HistoryList>
            <HistoryRow date="30.10.2026">Aufgenommen von Peter Keller</HistoryRow>
            <HistoryRow date="02.11.2026">Einkauf gebucht (Peter Keller)</HistoryRow>
          </HistoryList>
        </OverviewCard>
      </MantineProvider>,
    );

    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(screen.getByRole("list")).toBeInTheDocument();
    const date = screen.getByText("30.10.2026");
    expect(HISTORY_DATE_COLUMN_WIDTH).toBe(74);
    expect(date.style.flex).toBe("0 0 74px");
    expect(date.style.fontVariantNumeric).toBe("tabular-nums");
    const text = screen.getByText("Aufgenommen von Peter Keller");
    expect(text.style.fontWeight).toBe("400");
    expect(rows[0]).toHaveTextContent("30.10.2026Aufgenommen von Peter Keller");
  });
});
