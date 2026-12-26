/** The quality check as it is being filled in: no result is picked for the user. */
export interface CheckDraft {
  result: 'passed' | 'failed' | null
  note: string
  selfCheckReason: string
}

export const NO_CHECK: CheckDraft = { result: null, note: '', selfCheckReason: '' }
