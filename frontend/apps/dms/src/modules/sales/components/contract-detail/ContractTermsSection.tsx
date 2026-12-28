import type { UseQueryResult } from '@tanstack/react-query'
import { Alert, Card, Group, Loader, Select, Stack, Text } from '@mantine/core'
import { ScrollText } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { SalesContractTermRead, SalesContractTermsRead } from '../../../../api/types'
import { CHOICE_FIELD, contractTermMissing } from './useContractTerms'

export interface ContractTermsSectionProps {
  query: UseQueryResult<SalesContractTermsRead>
  isPending: boolean
  /** The signed-in user may write contracts; otherwise the chosen text is said, not picked (KAN-1649). */
  canWrite: boolean
  /** The host's own PATCH through its save queue; it says a refusal itself. */
  onPick: (patch: Record<string, unknown>) => Promise<void>
}

/**
 * KAN-1329 (Anto, 2026-12-22, option A; PRD-Sales FR-S-15) — the Kaufvertrag's legal texts. While
 * the contract is pending the seller picks one warranty and one payment line from the Betrieb's
 * short lists (Verwaltung › Betrieb › Standardtexte, A-RULE-0) and reads what will print, in the
 * contract's language; the reservation of ownership and the general terms are fixed. A signed
 * contract shows the words it was signed with; one signed before these texts shows nothing.
 */
export function ContractTermsSection({ query, isPending, canWrite, onPick }: ContractTermsSectionProps) {
  const { t, i18n } = useTranslation()
  const terms = query.data?.terms ?? []
  if (!isPending && !query.isError && terms.length === 0) return null

  const isSample = (term: SalesContractTermRead) => term.choices.some((c) => c.code === term.code && c.isSample)
  const nameOf = (choice: SalesContractTermRead['choices'][number]) =>
    (choice.titles as Record<string, string | undefined>)[i18n.language] ?? Object.values(choice.titles)[0] ?? choice.code

  return (
    <Card withBorder radius="md" padding="lg" component="section" aria-label={t('contractDetail.terms.title')} data-contract-part="terms" tabIndex={-1}>
      <Group gap="sm" mb="xs">
        <ScrollText size={20} />
        <Text component="h3" fw={600} fz="lg" m={0}>
          {t('contractDetail.terms.title')}
        </Text>
      </Group>
      {query.isLoading ? (
        <Loader size="sm" />
      ) : query.isError ? (
        <Alert color="red" role="alert">
          {t('contractDetail.terms.loadFailed')}
        </Alert>
      ) : (
        <Stack gap="md">
          {/* The open contract's hint asks for a choice: only of a user who makes it (KAN-1649). */}
          {(canWrite || !isPending) && (
            <Text size="sm" c="dimmed">
              {isPending ? t('contractDetail.terms.hint') : t('contractDetail.terms.signedHint')}
            </Text>
          )}
          {terms.map((term) => {
            const field = isPending ? CHOICE_FIELD[term.slot] : undefined
            const label = t(`contractDetail.terms.slot.${term.slot}`)
            const hasChoice = field !== undefined && (term.choices.length > 0 || term.chosenUnavailable)
            const chosen = term.choices.find((choice) => choice.code === term.code)
            return (
              <Stack key={term.slot} gap={4} data-testid={`contract-term-${term.slot}`}>
                {hasChoice && canWrite ? (
                  <Select
                    label={label}
                    data={term.choices.map((choice) => ({ value: choice.code, label: nameOf(choice) }))}
                    value={term.chosenUnavailable ? null : term.code}
                    error={term.chosenUnavailable ? t('contractDetail.terms.unavailable') : undefined}
                    onChange={(code) => {
                      if (code === null || code === term.code) return
                      onPick({ [field]: code }).catch(() => {})
                    }}
                    allowDeselect={false}
                    maw={480}
                  />
                ) : (
                  <>
                    <Text size="sm" fw={500}>
                      {label}
                    </Text>
                    {hasChoice && term.chosenUnavailable && (
                      <Text size="sm" c="red">
                        {t('contractDetail.terms.noLongerListed')}
                      </Text>
                    )}
                    {hasChoice && !term.chosenUnavailable && chosen && <Text size="sm">{nameOf(chosen)}</Text>}
                  </>
                )}
                {term.text !== null ? (
                  <Text size="sm" style={{ whiteSpace: 'pre-line' }}>
                    {term.text}
                  </Text>
                ) : (
                  !term.chosenUnavailable && (
                    <Text size="sm" c={term.code !== null || contractTermMissing(term) ? 'red' : 'dimmed'}>
                      {t(`contractDetail.terms.${term.code !== null ? 'noValue' : contractTermMissing(term) ? 'missing' : 'none'}`)}
                    </Text>
                  )
                )}
                {isSample(term) && (
                  <div>
                    <Badge tone="warning">{t('contractDetail.terms.sample')}</Badge>
                  </div>
                )}
              </Stack>
            )
          })}
          {terms.some(isSample) && (
            <Text size="xs" c="dimmed">
              {t('contractDetail.terms.sampleHint')}
            </Text>
          )}
        </Stack>
      )}
    </Card>
  )
}
