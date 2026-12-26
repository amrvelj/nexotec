import type { ComponentType, ReactNode } from 'react'
import type { ConfiguratorMode } from '../../configurationOptions'
import type { ConfiguratorFindPhaseProps } from './ConfiguratorFindPhase'
import type { ConfigurationRead } from '../../../../api/types'

/**
 * KAN-557 — a host that corrects the car's VIN through its own action owns
 * the configuration's VIN: the overlay never sends `vin` in its PATCH. A VIN
 * the user changed is handed to the host after the configuration's own saves
 * (fields, then options); the overlay closes only once the host resolves.
 * Applies to a saved configuration (`existing`) only. What the host says
 * comes from the host — the overlay names no host.
 */
export interface HostOwnedVin {
  /** Called with the changed VIN, normalised. Resolves once the host has
   * corrected it — the overlay then re-reads the configuration (its new
   * version and VIN) and commits; rejects with a `HostCommitError` when it
   * did not (cancelled, refused): the overlay stays open, the other fields
   * saved, and shows that message. */
  correctVin: (vin: string) => Promise<void>
  /** The VIN field's hint: how a changed VIN is applied. */
  hint: string
  /** Said in place when the VIN is emptied: the host cannot clear it. */
  clearRefused: string
  /** Set when this user may not correct the VIN: the field is read-only and
   * its hint is this reason. */
  readOnlyReason?: string
}

export interface ConfiguratorOverlayProps {
  /** The modes this host allows (PRD v1.4 mode matrix): offer Path B
   * `['build']`, valuation and the offer's trade-in `['record']`, the stock
   * pipeline both. With one mode there is **no mode switch at all**. */
  allowedModes?: ConfiguratorMode[]
  /** KAN-862 — whether phase 1 offers a manual (typed) configuration. A host
   * that takes only an identified car (the workshop's car before its VIN)
   * passes `false`. Default `true`. */
  allowManual?: boolean
  /** Prefilled from the host, changeable in phase 1 among `allowedModes`. */
  initialMode?: ConfiguratorMode
  /** C-F — reopen a saved configuration in phase 2 (edit, re-sync). */
  existing?: ConfigurationRead | null
  /** KAN-468 — a host that already knows the car (a valuation requested
   * from the vehicle) prefills phase 1's identification input with its VIN,
   * so nobody types it twice. */
  initialVin?: string
  /** KAN-950: the vehicle record the host already knows the car by (a valuation requested
   * from the Vehicle 360) — its readings are the mileage's last known value before the
   * configuration is linked to it. */
  knownVehicleId?: string | null
  /** Called with the saved configuration when the advisor commits. May be
   * async; a rejected `HostCommitError` is shown in the overlay. */
  onCommitted: (configuration: ConfigurationRead) => void | Promise<void>
  /** KAN-557 — the host corrects the VIN through its own action
   * (`HostOwnedVin`). Absent: the VIN is the configuration's, in its PATCH. */
  hostOwnsVin?: HostOwnedVin
  /** KAN-1208 (Anto, 21.12.2026): a host that lets the user go on without a configuration (the
   * valuation: «Ohne Konfigurator von Hand erfassen») names that step here; it sits in the bar of
   * the first phase, finding the car, as its outline button. Never offered while configuring. */
  skipConfigurator?: { label: string; onClick: () => void }
  /** KAN-1263 (Anto, 22.12.2026): a host with its own first step — the stock take-in's search —
   * draws phase 1 itself, from the overlay's own state and handlers. Default: `ConfiguratorFindPhase`. */
  findPhase?: ComponentType<ConfiguratorFindPhaseProps>
  /** KAN-1263: the main action's label where the host goes on to a step of its own after the save
   * (the stock take-in's «Weiter»). Default: «Konfiguration speichern» / «Speichern». */
  commitLabel?: string
  /** KAN-1263 (ADR-401): the host still holds what leaving would throw away — the stock take-in's
   * saved configuration, in no stock until the host's last step. While set, every way out
   * («Abbrechen», the layer's close button, Escape, a link out of the first step) asks first,
   * whatever is typed here. */
  unsavedAtHost?: boolean
  /** KAN-1296: what the user typed in the host's own step (`hostStep`) for this car. «Zurück zur
   * Auswahl» leads to another car, so it asks first while `typed`, and `discard` forgets it.
   * `unsavedAtHost` alone does not make it ask: the saved configuration stays saved. */
  hostEntries?: { typed: boolean; discard: () => void }
  /** KAN-1263: a step of the host's own after the save (the stock take-in's «Angaben fürs Lager»),
   * drawn in place of the configurator, which stays mounted and hidden under it: going back finds
   * the car as it was saved, and a further save corrects that configuration. `null` while the host
   * shows none. The overlay stays the layer's one close guard and asks the one discard question, so
   * the step leaves through `leaveTo` (asked first while something is unsaved, then `then` runs). */
  hostStep?: ((leaveTo: (then: () => void) => void) => ReactNode) | null
  /** Close without committing (the overlay's close button / Escape also
   * calls this via the host's `useOverlay().pop`). */
  onClose: () => void
}
