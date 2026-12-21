import { Badge, type BadgeTone } from "./Badge";

/**
 * KAN-947 — whether a vehicle's record is matched to a catalogue variant (`CatalogueMatchStatus`),
 * as the kit's pill, in the shared status vocabulary (§ Badges and Status): matched is the positive
 * outcome (success), unverified is neutral (slate) — nothing blocks a car that is not yet matched.
 * Until then Vehicle 360 and the Vehicles list drew a square upper-case Mantine badge.
 *
 * The kit maps a value to a tone only; `label` is required (KAN-110/KAN-181).
 */
export type CatalogueMatchStatus = "matched" | "unverified";

const TONE: Record<CatalogueMatchStatus, BadgeTone> = {
  matched: "success",
  unverified: "slate",
};

export function CatalogueMatchBadge({ status, label }: { status: CatalogueMatchStatus; label: string }) {
  return <Badge tone={TONE[status]}>{label}</Badge>;
}
