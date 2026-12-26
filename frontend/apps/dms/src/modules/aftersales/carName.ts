/**
 * KAN-942: the workshop names a car «Kontrollschild · Marke Modell». Where the plate stands as the
 * headline already (the phone's card and job), the line below it says the rest.
 */
export function carNameBesidePlate(vehicleLabel: string, plate: string | null | undefined): string {
  const prefix = `${plate ?? ''} · `
  return plate && vehicleLabel.startsWith(prefix) ? vehicleLabel.slice(prefix.length) : vehicleLabel
}
