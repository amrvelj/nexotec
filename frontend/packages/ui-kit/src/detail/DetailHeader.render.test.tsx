// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MantineProvider } from "@mantine/core";
import { DetailHeader } from "../index";
import { testTheme } from "../test/testTheme";

const header = (line?: string) => (
  <MantineProvider theme={testTheme}>
    <DetailHeader
      entityMark="W"
      title="VW Golf"
      businessKey="SA-2026-00001"
      badges={<span>Entwurf</span>}
      line={line && <div>{line}</div>}
      labels={{ moreActions: "Weitere Aktionen" }}
    />
  </MantineProvider>
);

describe("DetailHeader's line (KAN-1668)", () => {
  it("stands under the badges, in the record's header", () => {
    render(header("Weitere Aufträge: keine"));
    const line = screen.getByText("Weitere Aufträge: keine");
    expect(screen.getByText("Entwurf").compareDocumentPosition(line)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(line.parentElement).toContainElement(screen.getByRole("heading", { level: 1, name: "VW Golf" }));
  });

  it("without one the header ends with the badges", () => {
    render(header());
    expect(screen.getByText("Entwurf").parentElement?.nextElementSibling).toBeNull();
  });
});
