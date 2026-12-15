// KAN-1010: the test Betrieb is reset to its seeded state by KAN-962 (PR-7) at a deploy, not between
// two runs of a drive, so a run may find the records of the runs before it. A drive therefore makes
// the records it changes itself, under a name no other run has, and only reads the seed's.

/** A VIN of 17 characters no other run uses: «NXTDRV» and the last eleven digits of the run's
 * start in milliseconds (digits only, so never an I, O or Q). Unique for about three years of
 * runs a millisecond apart, far longer than one run of the robot is apart from the next. */
export function runVin(nowMs: number): string {
  const digits = String(Math.trunc(nowMs)).padStart(11, '0').slice(-11)
  return `NXTDRV${digits}`
}
