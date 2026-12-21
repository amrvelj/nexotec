import { Badge, type BadgeTone } from "./Badge";

/**
 * KAN-947 — a vehicle's lifecycle status (`VehicleStatus`, ADR-040: never stock state) as the kit's
 * pill, in the shared status vocabulary (§ Badges and Status): positive = success, neutral or
 * terminal = slate, blocking = destructive. Until then Vehicle 360 and the Vehicles list drew a
 * square upper-case Mantine badge, unlike every other status.
 *
 * The kit maps a value to a tone only. `label` is required: a kit badge never carries a
 * user-visible default string (KAN-110/KAN-181); the app passes the translated label.
 */
export type VehicleStatus = "active" | "exported" | "scrapped" | "stolen";

const TONE: Record<VehicleStatus, BadgeTone> = {
  active: "success",
  exported: "slate",
  scrapped: "slate",
  stolen: "destructive",
};

export function VehicleStatusBadge({ status, label }: { status: VehicleStatus; label: string }) {
  return (
    <Badge tone={TONE[status]} dot>
      {label}
    </Badge>
  );
}

/**
 * KAN-947 — whether a vehicle's record is matched to a catalogue variant (`CatalogueMatchStatus`),
 * as the kit's pill. The tones keep what the screens showed: matched in the brand purple, unverified
 * neutral.
 */
export type CatalogueMatchStatus = "matched" | "unverified";

const MATCH_TONE: Record<CatalogueMatchStatus, BadgeTone> = {
  matched: "purple",
  unverified: "slate",
};

export function CatalogueMatchBadge({ status, label }: { status: CatalogueMatchStatus; label: string }) {
  return <Badge tone={MATCH_TONE[status]}>{label}</Badge>;
}
