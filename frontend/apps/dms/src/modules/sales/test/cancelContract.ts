import { screen, within } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import i18n from '../../../i18n'

/** KAN-1330: opens «Stornieren …» from the contract's overflow and returns its dialog. */
export async function openCancelDialog(user: UserEvent, contractNumber = 'C-000001'): Promise<HTMLElement> {
  await user.click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  await user.click(await screen.findByRole('menuitem', { name: i18n.t('contractDetail.actions.cancel') }))
  return screen.findByRole('dialog', { name: i18n.t('contractDetail.cancelDialog.title', { contractNumber }) })
}

/** The dialog's submit, with `reason` typed first when one is given. */
export async function submitCancelDialog(user: UserEvent, dialog: HTMLElement, reason?: string): Promise<void> {
  if (reason !== undefined) await user.type(within(dialog).getByRole('textbox'), reason)
  await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.cancelDialog.submit') }))
}
