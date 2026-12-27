import { useState, type ReactNode } from 'react'
import { Anchor, Button, Group, Paper, SimpleGrid, Skeleton, Stack, Text, UnstyledButton } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Trans, useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { purple, radius, semantic, shadow, slate, white } from '@nexotec/ui-kit'
import { api } from '../../../../api/client'
import type { PackageJobCreate, ServiceOrderRead, ServicePackageList, ServicePackageRead } from '../../../../api/types'
import { useAuth } from '../../../../auth/AuthContext'
import { useCanWrite } from '../../../../auth/useCanWrite'
import { apiRefusalText } from '../../../../shared/apiRefusal'
import { entryName } from '../../../../shared/displayNames'
import { packageTimeText } from '../../../../shared/packageTime'
import { useIdempotencyKey } from '../../../../shared/useIdempotencyKey'
import { useOrderTurns } from '../../orderTurns'
import { RefusalAlert } from '../order-detail/RefusalAlert'
import { PackageSearch } from './PackageSearch'

export interface PackageQuickChoiceProps {
  /** `chips`: a row above the groups (the order page). `large`: buttons four in a row, each with its
   * time, the search always open — the step «Arbeiten» of the guide for a new order (KAN-1361). */
  form: 'chips' | 'large'
  /** An order that takes new groups and that the user may change; the host decides both. */
  order: Pick<ServiceOrderRead, 'id' | 'version' | 'jobs'>
  onOrder: (order: ServiceOrderRead) => void
  onReload: () => void
  /** Work of no package: the host's own dialog («Eigene Gruppe», «Eigene Arbeit erfassen»). */
  onOwnWork: () => void
}

/** What the line under the buttons says: the group a click made, or that the package was there already. */
type Said = { kind: 'added'; jobId: string } | { kind: 'already'; packageId: string }

const Name = ({ name }: { name: string }) => <strong>{name}</strong>

/**
 * KAN-1667 — «Schnellwahl»: the packages the Betrieb marked in its Servicekatalog as buttons, in its
 * order, and a search for every other one. One click is one write (`POST …/package-jobs`): the package
 * stands on the order as a group of its own, without a dialog. «Rückgängig» deletes that group.
 *
 * The order does not know which package a group came from (check 45): a package counts as being on it
 * while a group carries exactly the package's name as typed and was not declined (a removed group is no
 * longer among the order's groups). A click on such a package adds nothing and says so.
 *
 * One component with two forms (criterion 16), so the order page and the guide cannot part ways.
 */
export function PackageQuickChoice({ form, order, onOrder, onReload, onOwnWork }: PackageQuickChoiceProps) {
  const { t, i18n } = useTranslation()
  const { activeDealership } = useAuth()
  const dealershipId = activeDealership?.id ?? ''
  const queryClient = useQueryClient()
  const mayChangeCatalogue = useCanWrite('service_packages')
  const idempotency = useIdempotencyKey()
  const turns = useOrderTurns()
  const [searchOpen, setSearchOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [said, setSaid] = useState<Said | null>(null)
  const [refused, setRefused] = useState<{ error: unknown; fallbackKey: string } | null>(null)

  // The read of the position dialog «Aus dem Katalog»: one request for both.
  const catalogue = useQuery({
    queryKey: ['service-catalogue', dealershipId, 'packages', 'active'],
    queryFn: () => api.get<ServicePackageList>(`/dealerships/${dealershipId}/aftersales/service-packages?active=true`),
    enabled: dealershipId !== '',
  })
  const packages = catalogue.data?.items ?? []
  const quickChoice = catalogue.data?.quickChoice.packageIds ?? []
  const marked = quickChoice.flatMap((id) => packages.find((pkg) => pkg.id === id) ?? [])

  const nameOf = (pkg: ServicePackageRead) => entryName(pkg, i18n.language)
  const isOnOrder = (pkg: ServicePackageRead) => order.jobs.some((job) => job.name === pkg.name && job.answerState !== 'declined')

  const add = async (pkg: ServicePackageRead) => {
    setRefused(null)
    if (isOnOrder(pkg)) {
      setSaid({ kind: 'already', packageId: pkg.id })
      setQuery('')
      return
    }
    if (turns.pending) return
    setSaid(null)
    const before = new Set(order.jobs.map((job) => job.id))
    const path = `/service-orders/${order.id}/package-jobs`
    const body: PackageJobCreate = { servicePackageId: pkg.id }
    try {
      await turns.takeTurn(`quick-choice:${pkg.id}`, async () => {
        const updated = await api.post<ServiceOrderRead>(path, body, {
          'If-Match': String(order.version),
          ...idempotency.headers([path, body]),
        })
        idempotency.renew()
        const made = updated.jobs.find((job) => !before.has(job.id))
        setSaid(made ? { kind: 'added', jobId: made.id } : null)
        setQuery('')
        onOrder(updated)
      })
    } catch (error) {
      setRefused({ error, fallbackKey: 'quickChoice.saveError' })
      // A package set inactive or changed meanwhile leaves the buttons too.
      void queryClient.invalidateQueries({ queryKey: ['service-catalogue', dealershipId] })
    }
  }

  const undo = async (jobId: string) => {
    setRefused(null)
    try {
      await turns.takeTurn('quick-choice:undo', async () => {
        onOrder(await api.delete<ServiceOrderRead>(`/service-orders/${order.id}/jobs/${jobId}`, { 'If-Match': String(order.version) }))
        setSaid(null)
      })
    } catch (error) {
      setRefused({ error, fallbackKey: 'quickChoice.undoError' })
    }
  }

  // The line is said only while it is true: a group deleted or answered below takes it away.
  const madeGroup = said?.kind === 'added' ? order.jobs.find((job) => job.id === said.jobId) : undefined
  const added = madeGroup?.answerState === 'draft' || madeGroup?.answerState === 'waiting' ? madeGroup : undefined
  const already = said?.kind === 'already' ? packages.find((pkg) => pkg.id === said.packageId && isOnOrder(pkg)) : undefined

  const chip = (pkg: ServicePackageRead) => {
    const on = isOnOrder(pkg)
    return (
      <Button
        key={pkg.id}
        size="xs"
        radius="xl"
        variant="default"
        aria-pressed={on}
        disabled={turns.pending}
        loading={turns.busy === `quick-choice:${pkg.id}`}
        onClick={() => void add(pkg)}
        style={on ? { borderColor: purple[6], backgroundColor: purple[0], color: purple[9] } : undefined}
      >
        <span aria-hidden="true">{on ? '✓' : '+'}&nbsp;</span>
        {nameOf(pkg)}
      </Button>
    )
  }

  const large = (pkg: ServicePackageRead) => {
    const on = isOnOrder(pkg)
    return (
      <UnstyledButton
        key={pkg.id}
        aria-pressed={on}
        disabled={turns.pending}
        onClick={() => void add(pkg)}
        px="md"
        py="xs"
        mih={76}
        style={{
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'center',
          gap: 3,
          minWidth: 0,
          borderRadius: radius.lg,
          border: `1px solid ${on ? purple[6] : slate[3]}`,
          // The second pixel of a chosen button's border moves nothing.
          boxShadow: on ? `inset 0 0 0 1px ${purple[6]}` : shadow.sm,
          backgroundColor: on ? purple[0] : white,
          color: on ? purple[9] : slate[9],
          opacity: turns.pending ? 0.6 : undefined,
        }}
      >
        <Group gap={6} wrap="nowrap" align="baseline">
          {on && (
            <Text component="span" aria-hidden="true" fw={700} size="sm" style={{ color: purple[7] }}>
              ✓
            </Text>
          )}
          <Text component="span" fw={600} size="sm" lh={1.25} lineClamp={2}>
            {nameOf(pkg)}
          </Text>
        </Group>
        <Text component="span" size="xs" fw={on ? 600 : undefined} style={{ color: on ? purple[7] : slate[5] }}>
          {on ? t('quickChoice.onOrder') : packageTimeText(t, pkg)}
        </Text>
      </UnstyledButton>
    )
  }

  /** What stands in place of the buttons fills the rest of the row; the large form stacks, where the same
   * rule would be a height. */
  const inPlace = form === 'chips' ? { flex: '1 1 320px' } : undefined

  /** In place of the buttons: nothing marked yet, or a catalogue without a package. */
  const instead = (sentence: string) => (
    <Group
      gap="sm"
      px="md"
      py="sm"
      style={{ ...inPlace, border: `1px dashed ${slate[3]}`, borderRadius: radius.lg }}
      data-testid="quick-choice-empty"
    >
      <Text size="sm" style={{ flex: '1 1 280px', color: slate[6] }}>
        {sentence}
      </Text>
      {mayChangeCatalogue && (
        <Anchor component={Link} to="/administration/workshop/service-catalogue" size="sm" fw={600}>
          {t('quickChoice.openCatalogue')}
        </Anchor>
      )}
    </Group>
  )

  const buttons = (drawn: (list: ServicePackageRead[]) => ReactNode) => {
    if (catalogue.isError) {
      return (
        <Text size="sm" c="red" role="alert" style={inPlace}>
          {apiRefusalText(t, catalogue.error, 'quickChoice.loadError')}
        </Text>
      )
    }
    if (!catalogue.data) return <Skeleton height={form === 'chips' ? 30 : 76} style={inPlace} />
    if (packages.length === 0) return instead(t('quickChoice.noPackage'))
    if (marked.length === 0) return instead(t('quickChoice.noneMarked'))
    return drawn(marked)
  }

  const search = (
    <PackageSearch
      packages={packages}
      quickChoice={quickChoice}
      isOnOrder={isOnOrder}
      query={query}
      onQueryChange={setQuery}
      onPick={(pkg) => void add(pkg)}
      held={turns.pending}
      autoFocus={form === 'chips'}
    />
  )

  const line = (added || already) && (
    <Group
      role="status"
      justify="space-between"
      wrap="nowrap"
      px="sm"
      py={7}
      style={{
        borderRadius: radius.md,
        border: `1px solid ${added ? semantic.success.border : slate[2]}`,
        backgroundColor: added ? semantic.success.surface : slate[0],
        color: added ? semantic.success.ink : slate[7],
      }}
      data-testid="quick-choice-line"
    >
      <Text component="span" size="sm">
        {added ? (
          <Trans i18nKey={form === 'chips' ? 'quickChoice.added' : 'quickChoice.addedShort'} components={{ name: <Name name={added.name} /> }} />
        ) : (
          already && t('quickChoice.already', { name: nameOf(already) })
        )}
      </Text>
      {added && (
        <Button
          size="compact-sm"
          variant="transparent"
          td="underline"
          px={0}
          disabled={turns.pending}
          loading={turns.busy === 'quick-choice:undo'}
          onClick={() => void undo(added.id)}
          style={{ color: semantic.success.ink, flexShrink: 0 }}
        >
          {t('quickChoice.undo')}
        </Button>
      )}
    </Group>
  )

  const refusal = refused && (
    <RefusalAlert
      error={refused.error}
      fallbackKey={refused.fallbackKey}
      onReload={() => {
        setRefused(null)
        onReload()
      }}
      onDismiss={() => setRefused(null)}
    />
  )

  if (form === 'large') {
    return (
      <Stack gap="sm">
        <Group gap="sm" align="baseline">
          <Text fw={700} size="sm">
            {t('quickChoice.title')}
          </Text>
          <Text size="sm" c="dimmed">
            {t('quickChoice.hint')}
          </Text>
        </Group>
        {buttons((list) => (
          <SimpleGrid cols={{ base: 2, sm: 4 }} spacing={10} role="group" aria-label={t('quickChoice.title')}>
            {list.map(large)}
          </SimpleGrid>
        ))}
        <Group gap="sm" wrap="nowrap" align="flex-start">
          <div style={{ flex: '1 1 auto', minWidth: 0 }}>{search}</div>
          <Button variant="default" onClick={onOwnWork} style={{ flexShrink: 0 }}>
            {t('quickChoice.ownWork')}
          </Button>
        </Group>
        {line}
        {refusal}
      </Stack>
    )
  }

  return (
    <Paper component="section" withBorder radius="md" px="md" py="sm" aria-label={t('quickChoice.title')} data-testid="quick-choice">
      <Stack gap="sm">
        <Group gap="xs">
          <Text fw={700} size="sm" mr={4}>
            {t('quickChoice.title')}
          </Text>
          {buttons((list) => list.map(chip))}
          <Group gap="xs" wrap="nowrap" ml="auto">
            <Button size="compact-sm" variant="subtle" aria-expanded={searchOpen} onClick={() => setSearchOpen((open) => !open)}>
              {t('quickChoice.search')}
            </Button>
            {/* KAN-1277: the header names the step «Gruppe hinzufügen» too when it is due; a drive finds this one by its test id. */}
            <Button size="compact-sm" variant="subtle" onClick={onOwnWork} data-testid="jobs-add">
              {t('quickChoice.ownGroup')}
            </Button>
          </Group>
        </Group>
        {searchOpen && search}
        {line}
        {refusal}
      </Stack>
    </Paper>
  )
}
