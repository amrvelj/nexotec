/**
 * KAN-1719 — closes the dialog that sent, never the one opened since: `setDialog(closeOnly(dialog))`.
 *
 * A page keeps what its dialog is open for in one state. An answer may come after that dialog was left
 * (a slow route outlasts the 30 seconds a dialog holds, ADR-466; Browser back), and `setDialog(null)` then
 * closed whichever one was open by that time. `sent` is the state the change was sent from; a dialog
 * without a record of its own opens with a fresh object, so that two openings are told apart.
 */
export const closeOnly =
  (sent: unknown) =>
  <T>(open: T | null): T | null =>
    open === sent ? null : open
