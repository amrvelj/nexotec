import { fireEvent, screen, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import i18n from '../../../i18n'

/** KAN-1563: «Vertrag bestätigen» opens a dialog that asks once; this presses its submit. */
export async function confirmInDialog(user?: UserEvent): Promise<void> {
  const dialog = await screen.findByRole('dialog', { name: i18n.t('contractDetail.confirmDialog.title') })
  const submit = within(dialog).getByRole('button', { name: i18n.t('contractDetail.confirmDialog.submit') })
  if (user) await user.click(submit)
  else fireEvent.click(submit)
}
