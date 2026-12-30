import { useState } from 'react'
import { useRefusal } from './useRefusal'

/** Runs a save, keeping its refusal on the dialog (a stale version offers a reload). */
export function useSave(fallbackKey: string) {
  const { refusal, refuse, clear, reloadLabel } = useRefusal(fallbackKey)
  const [submitting, setSubmitting] = useState(false)
  const submit = async (call: () => Promise<void>) => {
    setSubmitting(true)
    clear()
    try {
      await call()
    } catch (err) {
      refuse(err)
    } finally {
      setSubmitting(false)
    }
  }
  return { refusal, reloadLabel, submitting, submit }
}
