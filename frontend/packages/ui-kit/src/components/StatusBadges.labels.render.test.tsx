// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { Badge } from "./Badge";
import { ConnectionStatusBadge } from "./ConnectionStatusBadge";
import { LifecycleStatusBadge } from "./LifecycleStatusBadge";
import { ValuationSourceBadge } from "./ValuationSourceBadge";
import { ContactTypeBadge } from "./ContactTypeBadge";
import { StockLifecycleBadge } from "./StockLifecycleBadge";
import { StockConditionBadge } from "./StockConditionBadge";
import { StockReservationBadge } from "./StockReservationBadge";
import { SalesStatusBadge } from "./SalesStatusBadge";
import { SalesTypeBadge } from "./SalesTypeBadge";
import { ValuationStatusBadge } from "./ValuationStatusBadge";
import { ServiceOrderStateBadge } from "./ServiceOrderStateBadge";
import { CatalogueMatchBadge } from "./CatalogueMatchBadge";
import { VehicleStatusBadge } from "./VehicleStatusBadge";

// KAN-110 / KAN-181 — a kit badge never carries a user-visible default
// string: `label` is required and is the only text the badge renders. The
// kit cannot import the app's i18n, so the app passes the translation; these
// render each badge under a French label and prove the former German /
// English defaults are gone from the DOM.

describe("status badges render only the label they are given", () => {
  it("ConnectionStatusBadge: the French label, never the former German default", () => {
    render(<ConnectionStatusBadge status="connected" label="Connectée" />);
    expect(screen.getByText("Connectée")).toBeInTheDocument();
    expect(screen.queryByText("Verbunden")).not.toBeInTheDocument();
  });

  it("LifecycleStatusBadge: the French label, never the former English default", () => {
    render(<LifecycleStatusBadge status="do_not_contact" label="Ne pas contacter" />);
    expect(screen.getByText("Ne pas contacter")).toBeInTheDocument();
    expect(screen.queryByText("Do not contact")).not.toBeInTheDocument();
  });

  it("LifecycleStatusBadge keeps the struck-through tone for merged, label aside", () => {
    render(<LifecycleStatusBadge status="merged" label="Fusionné" />);
    expect(screen.getByText("Fusionné")).toHaveStyle({ textDecoration: "line-through" });
  });

  it("ValuationSourceBadge: the French label, never the former German default", () => {
    render(<ValuationSourceBadge source="manual" label="Manuel" />);
    expect(screen.getByText("Manuel")).toBeInTheDocument();
    expect(screen.queryByText("Manuell")).not.toBeInTheDocument();
  });

  // KAN-334 — the seven badges that still carried a default label.
  it.each([
    ["ContactTypeBadge", () => <ContactTypeBadge type="business" label="Entreprise" />, "Entreprise", "Business"],
    ["StockLifecycleBadge", () => <StockLifecycleBadge status="in_stock" label="En stock" />, "En stock", "In stock"],
    ["StockConditionBadge", () => <StockConditionBadge condition="demo" label="Démonstration" />, "Démonstration", "Vorführwagen"],
    ["StockReservationBadge", () => <StockReservationBadge state="reserved" label="Réservé" />, "Réservé", "Reserved"],
    ["SalesStatusBadge", () => <SalesStatusBadge status="confirmed" label="Confirmé" />, "Confirmé", "Bestätigt"],
    ["SalesTypeBadge", () => <SalesTypeBadge entityType="offer" label="Offre" />, "Offre", "Offerte"],
    ["ValuationStatusBadge", () => <ValuationStatusBadge status="valid" label="Valide" />, "Valide", "Gültig"],
    // KAN-810 — never had a default; pinned so it never gains one.
    ["ServiceOrderStateBadge", () => <ServiceOrderStateBadge state="cancelled" label="Annulé" />, "Annulé", "Storniert"],
    // KAN-947 — never had a default; pinned so it never gains one.
    ["VehicleStatusBadge", () => <VehicleStatusBadge status="stolen" label="Volé" />, "Volé", "Gestohlen"],
    ["CatalogueMatchBadge", () => <CatalogueMatchBadge status="unverified" label="Non confirmé" />, "Non confirmé", "Unbestätigt"],
  ])("%s: the French label, never the former default", (_name, ui, label, formerDefault) => {
    render(ui());
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.queryByText(formerDefault)).not.toBeInTheDocument();
  });
});

// KAN-947 — a vehicle's status speaks the shared status vocabulary: positive green, terminal slate,
// blocking red; the catalogue match: matched positive, unverified neutral.
describe("vehicle badges map each value to its tone", () => {
  it.each([
    ["active", "success"],
    ["exported", "slate"],
    ["scrapped", "slate"],
    ["stolen", "destructive"],
  ] as const)("VehicleStatusBadge %s is %s", (status, tone) => {
    const { unmount } = render(<VehicleStatusBadge status={status} label="x" />);
    const reference = render(<Badge tone={tone}>y</Badge>);
    expect(screen.getByText("x").style.color).toBe(screen.getByText("y").style.color);
    unmount();
    reference.unmount();
  });

  it.each([
    ["matched", "success"],
    ["unverified", "slate"],
  ] as const)("CatalogueMatchBadge %s is %s", (status, tone) => {
    const { unmount } = render(<CatalogueMatchBadge status={status} label="x" />);
    const reference = render(<Badge tone={tone}>y</Badge>);
    expect(screen.getByText("x").style.backgroundColor).toBe(screen.getByText("y").style.backgroundColor);
    unmount();
    reference.unmount();
  });
});
