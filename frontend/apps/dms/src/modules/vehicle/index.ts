// The vehicle module's one door (ADR-161, KAN-636): the vehicle, the catalogue
// and the configurator. Production code outside src/modules/vehicle/ imports
// what it needs from here, never from a file inside; the router (App.tsx)
// lazy-loads the pages by path so each stays its own chunk, and tests may
// reach in to render what they test. A door never names a page (rule 4): the
// configurator overlay and the cards its hosts (stock, valuation, the deal
// workspace) show live in components/configurator/, and the plate holders a
// refused invoice request names in components/vehicle-detail/. What the shell
// or several modules use is in src/shared/.
// architecture/module-boundaries.test.ts enforces it.
export { ConfigurationSummaryCard } from './components/configurator/ConfigurationSummaryCard'
export { ConfiguratorOverlay, type HostOwnedVin } from './components/configurator/ConfiguratorOverlay'
// KAN-1263: the stock take-in draws the configurator's first step itself, from the same parts.
export { type ConfiguratorFindPhaseProps } from './components/configurator/ConfiguratorFindPhase'
export { IdentificationPanel, type IdentificationGate } from './components/configurator/IdentificationPanel'
export { CatalogueBrowseGrid } from './components/catalogue/CatalogueBrowseGrid'
// KAN-948: a make typed by hand proposes the catalogue's brands — the valuation dialog, later the guide (KAN-1553).
export { BrandField } from './components/catalogue/BrandField'
export { HostCommitError } from './components/configurator/hostCommitError'
export { HostConfigurationCard } from './components/configurator/HostConfigurationCard'
export { CANTON_CODES, holdersOf, type PlateHolder } from './components/vehicle-detail/plateRefusal'
// KAN-810: the workshop order's «Fahrzeug erfassen» is this create step, never a copy of it.
export { VehicleCreateDialog } from './components/VehicleCreateDialog'
// KAN-919/KAN-1004: a car's name, each part said once — the one composition of brand, model and variant.
export { vehicleLabel } from './vehicleLabels'
// KAN-260: a stored reference code's label (fuel, gearbox …) — the stock car page's key facts (KAN-1265).
export { useReferenceLabelLookup } from './hooks/useReferenceLabelLookup'
// KAN-1604: a coded value the provider sent and Nexotec has not mapped, «Unbekannt (Code 11)» with its hint.
export { UnmappedCodeValue } from './components/UnmappedCodeValue'
// KAN-1265 PR 9b (ADR-417): what a built car cost on top of its variant, the server's price lines.
export { ConfigurationPaidExtras } from './components/configurator/ConfigurationPaidExtras'
export { hasPaidExtras } from './paidExtras'
