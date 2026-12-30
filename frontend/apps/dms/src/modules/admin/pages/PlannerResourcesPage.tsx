import { useRef, useState } from 'react'
import { Alert, Skeleton, Stack, Text } from '@mantine/core'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api } from '../../../api/client'
import type {
  LocationList,
  PersonCandidateList,
  QualificationList,
  ResourceList,
  ResourceRead,
  SampleConfirmations,
  TechnicianTypeList,
  WorkplaceTypeList,
} from '../../../api/types'
import { useCanWrite } from '../../../auth/useCanWrite'
import { PlannerBaseValuesLine } from '../components/administration/BaseValuesLine'
import { ConfirmDialog } from '../../../shared/ConfirmDialog'
import { ListEntryDialog, ResourceDialog, WorkingHoursDialog, type ListEntry, type PlannerList } from '../components/plannerResources/PlannerDialogs'
import { PlannerListSection } from '../components/plannerResources/PlannerListSection'
import { ResourcesSection } from '../components/plannerResources/ResourcesSection'
import { RefusalAlert } from '../../../shared/RefusalAlert'
import { entryName } from '../../../shared/displayNames'
import { useRefusal } from '../../../shared/useRefusal'
import { useSettingArea } from '../components/settings/useSettings'
import { closeOnly } from '../../../shared/closeOnly'
import { useAdministeredDealership } from '../../../shared/useAdministeredDealership'
import { apiRefusalText } from '../../../shared/apiRefusal'

const plannerKey = (dealershipId: string) => ['planner-resources', dealershipId]

const LIST_PATHS: Record<PlannerList, string> = {
  workplaceTypes: 'workplace-types',
  technicianTypes: 'technician-types',
  qualifications: 'qualifications',
}

/**
 * Dealer Administration › Planner resources (KAN-808, S7 of Aftersales slice 1;
 * A-RULE-0: the planner's master data is configured here, nowhere else). The
 * planner's two settings — O6, the grid, and O7, the length of a drop-off or
 * pick-up slot — are Grundwerte: one read-only line here, changed on Erweitert
 * › Grundwerte only (KAN-910 criterion 27, D-A-48); then the
 * three lists (workplace types, technician types, qualifications), and the
 * resources: people and workplaces per location, with their type,
 * qualifications and a person's working hours to read (entered in the
 * person's working patterns, KAN-1872).
 *
 * Aftersales and the manager read; the manager writes (`planner_resources`).
 * Every write to a versioned row sends If-Match; a stale version offers a
 * reload. No booking here: the planner itself is KAN-809.
 */
export function PlannerResourcesPage() {
  const { t, i18n } = useTranslation()
  const { dealershipId } = useAdministeredDealership()
  const canWrite = useCanWrite('planner_resources')
  const queryClient = useQueryClient()
  const base = `/dealerships/${dealershipId}`
  const planning = `${base}/planning`
  const enabled = dealershipId !== ''

  const workplaceTypes = useQuery({
    queryKey: [...plannerKey(dealershipId), 'workplace-types'],
    queryFn: () => api.get<WorkplaceTypeList>(`${planning}/workplace-types`),
    enabled,
  })
  const technicianTypes = useQuery({
    queryKey: [...plannerKey(dealershipId), 'technician-types'],
    queryFn: () => api.get<TechnicianTypeList>(`${planning}/technician-types`),
    enabled,
  })
  const qualifications = useQuery({
    queryKey: [...plannerKey(dealershipId), 'qualifications'],
    queryFn: () => api.get<QualificationList>(`${planning}/qualifications`),
    enabled,
  })
  // Inactive ones too: they stay listed (reactivate) and count as using a list entry.
  const resources = useQuery({
    queryKey: [...plannerKey(dealershipId), 'resources'],
    queryFn: () => api.get<ResourceList>(`${planning}/resources?includeInactive=true`),
    enabled,
  })
  // Read under the write row: only the manager, who adds people, asks.
  const candidates = useQuery({
    queryKey: [...plannerKey(dealershipId), 'person-candidates'],
    queryFn: () => api.get<PersonCandidateList>(`${planning}/person-candidates`),
    enabled: enabled && canWrite,
  })
  const locations = useQuery({
    queryKey: ['locations', dealershipId],
    queryFn: () => api.get<LocationList>(`${base}/locations`),
    enabled,
  })
  // The same query the Grundwerte line reads: a failed read is said once, above.
  const settings = useSettingArea(dealershipId, 'planning')

  const { refusal, refuse, clear, reloadLabel } = useRefusal('plannerResources.saveError')
  const [entryDialog, setEntryDialog] = useState<{ list: PlannerList; entry: ListEntry | null } | null>(null)
  const [deleting, setDeleting] = useState<{ list: PlannerList; entry: ListEntry } | null>(null)
  const [resourceDialog, setResourceDialog] = useState<{ kind: 'person' | 'workplace'; resource: ResourceRead | null } | null>(
    null,
  )
  const [hoursFor, setHoursFor] = useState<ResourceRead | null>(null)
  const [deactivating, setDeactivating] = useState<ResourceRead | null>(null)
  // KAN-1639: how many samples «Alle bestätigen» could not confirm (changed or gone meanwhile).
  const [notConfirmed, setNotConfirmed] = useState(0)

  const refresh = () => queryClient.invalidateQueries({ queryKey: plannerKey(dealershipId) })
  // A stale version: every dialog closes and the screen reads what is there now.
  const reload = () => {
    clear()
    setEntryDialog(null)
    setDeleting(null)
    setResourceDialog(null)
    setHoursFor(null)
    setDeactivating(null)
    void refresh()
    void locations.refetch()
  }
  // KAN-842: one write at a time from «Bestätigen» and «Reaktivieren» — a double click would
  // send the same If-Match twice and the second would come back stale.
  const inFlight = useRef(false)
  const run = async (call: () => Promise<unknown>) => {
    if (inFlight.current) return
    inFlight.current = true
    clear()
    setNotConfirmed(0)
    try {
      await call()
      await refresh()
    } catch (err) {
      refuse(err)
    } finally {
      inFlight.current = false
    }
  }

  const resourceRows = resources.data?.items ?? []
  const usage = (list: PlannerList) => (id: string) =>
    resourceRows.filter((resource) =>
      list === 'workplaceTypes'
        ? resource.workplaceTypeId === id
        : list === 'technicianTypes'
          ? resource.technicianTypeId === id
          : resource.qualificationIds.includes(id),
    ).length
  const lists: Record<PlannerList, ListEntry[] | undefined> = {
    workplaceTypes: workplaceTypes.data?.items,
    technicianTypes: technicianTypes.data?.items,
    qualifications: qualifications.data?.items,
  }
  // The locations too (KAN-842): the resource groups wait for them, so a failed read must say so.
  const loadError = [workplaceTypes, technicianTypes, qualifications, resources, settings, locations].find((query) => query.isError)
  const loading = [workplaceTypes, technicianTypes, qualifications, resources, settings, locations].some((query) => query.isLoading)
  const activeLocations = (locations.data?.items ?? []).filter((location) => location.isActive)
  const name = (entry: ListEntry) => entryName(entry, i18n.language)
  const resourceName = (resource: ResourceRead) => (resource.kind === 'person' ? resource.userLabel : resource.name) ?? ''

  return (
    <Stack gap="md">
      <Text c="dimmed" fz="sm">
        {t('plannerResources.subtitle')}
      </Text>
      {loadError && (
        <Alert color="red" role="alert">
          {apiRefusalText(t, loadError.error, 'plannerResources.loadError')}
        </Alert>
      )}
      <RefusalAlert refusal={refusal} reloadLabel={reloadLabel} onReload={reload} onClose={clear} />
      {notConfirmed > 0 && (
        <Alert color="yellow" role="status" withCloseButton closeButtonLabel={t('common.dismiss')} onClose={() => setNotConfirmed(0)}>
          {t('plannerResources.samples.notConfirmed', { count: notConfirmed })}
        </Alert>
      )}
      {loading && <Skeleton height={240} radius="md" />}
      {/* KAN-842: not beside a load error — a role that may not even read sees no entries. */}
      {!loading && !canWrite && !loadError && (
        <Text c="dimmed" fz="sm">
          {t('plannerResources.readOnly')}
        </Text>
      )}

      <PlannerBaseValuesLine dealershipId={dealershipId} />

      {(['workplaceTypes', 'technicianTypes', 'qualifications'] as const).map((list) => {
        const entries = lists[list]
        if (!entries) return null
        const path = `${planning}/${LIST_PATHS[list]}`
        return (
          <PlannerListSection
            key={list}
            list={list}
            entries={entries}
            usage={usage(list)}
            canWrite={canWrite}
            onAdd={() => setEntryDialog({ list, entry: null })}
            onEdit={(entry) => setEntryDialog({ list, entry })}
            onConfirm={(entry) =>
              void run(() => api.post(`${path}/${entry.id}/confirmation`, undefined, { 'If-Match': String(entry.version) }))
            }
            onConfirmAll={(samples) =>
              void run(async () => {
                const entries = samples.map((entry) => ({ id: entry.id, version: entry.version }))
                const answer = await api.post<SampleConfirmations>(`${path}/confirmations`, { entries })
                setNotConfirmed(answer.refused.length)
              })
            }
            onDelete={(entry) => setDeleting({ list, entry })}
          />
        )
      })}

      {/* KAN-842: the groups wait for the locations, so none shows «Standort inaktiv» meanwhile. */}
      {resources.data && locations.data && (
        <ResourcesSection
          resources={resourceRows}
          locations={locations.data?.items ?? []}
          workplaceTypes={workplaceTypes.data?.items ?? []}
          technicianTypes={technicianTypes.data?.items ?? []}
          qualifications={qualifications.data?.items ?? []}
          canWrite={canWrite}
          onAddPerson={() => setResourceDialog({ kind: 'person', resource: null })}
          onAddWorkplace={() => setResourceDialog({ kind: 'workplace', resource: null })}
          onEdit={(resource) => setResourceDialog({ kind: resource.kind, resource })}
          onWorkingHours={setHoursFor}
          onDeactivate={setDeactivating}
          onReactivate={(resource) =>
            void run(() =>
              api.patch(`${planning}/resources/${resource.id}`, { isActive: true }, { 'If-Match': String(resource.version) }),
            )
          }
        />
      )}

      {entryDialog && (
        <ListEntryDialog
          list={entryDialog.list}
          entry={entryDialog.entry}
          onClose={() => setEntryDialog(closeOnly(entryDialog))}
          onReload={reload}
          onSave={async (body) => {
            const path = `${planning}/${LIST_PATHS[entryDialog.list]}`
            const entry = entryDialog.entry
            if (entry && body) {
              await api.patch(`${path}/${entry.id}`, body, { 'If-Match': String(entry.version) })
            } else if (!entry && body) {
              await api.post(path, body)
            }
            setEntryDialog(closeOnly(entryDialog))
            await refresh()
          }}
        />
      )}
      {deleting && (
        <ConfirmDialog
          title={t(`plannerResources.${deleting.list}.deleteTitle`)}
          body={t('plannerResources.actions.deleteBody', { name: name(deleting.entry) })}
          actionLabel={t('plannerResources.actions.delete')}
          fallbackKey="plannerResources.saveError"
          onClose={() => setDeleting(closeOnly(deleting))}
          onReload={reload}
          onConfirm={async () => {
            await api.delete(`${planning}/${LIST_PATHS[deleting.list]}/${deleting.entry.id}`, {
              'If-Match': String(deleting.entry.version),
            })
            setDeleting(closeOnly(deleting))
            await refresh()
          }}
        />
      )}
      {resourceDialog && (
        <ResourceDialog
          kind={resourceDialog.kind}
          resource={resourceDialog.resource}
          candidates={candidates.data?.items ?? []}
          locations={activeLocations}
          workplaceTypes={workplaceTypes.data?.items ?? []}
          technicianTypes={technicianTypes.data?.items ?? []}
          qualifications={qualifications.data?.items ?? []}
          onClose={() => setResourceDialog(closeOnly(resourceDialog))}
          onReload={reload}
          onSave={async (body) => {
            const resource = resourceDialog.resource
            if (resource && body) {
              await api.patch(`${planning}/resources/${resource.id}`, body, { 'If-Match': String(resource.version) })
            } else if (!resource && body) {
              await api.post(`${planning}/resources`, { kind: resourceDialog.kind, ...body })
            }
            setResourceDialog(closeOnly(resourceDialog))
            await refresh()
          }}
        />
      )}
      {hoursFor && (
        <WorkingHoursDialog resource={hoursFor} onClose={() => setHoursFor(closeOnly(hoursFor))} />
      )}
      {deactivating && (
        <ConfirmDialog
          title={t('plannerResources.deactivate.title')}
          body={t('plannerResources.deactivate.body', { name: resourceName(deactivating) })}
          actionLabel={t('plannerResources.actions.deactivate')}
          fallbackKey="plannerResources.saveError"
          onClose={() => setDeactivating(closeOnly(deactivating))}
          onReload={reload}
          onConfirm={async () => {
            await api.patch(
              `${planning}/resources/${deactivating.id}`,
              { isActive: false },
              { 'If-Match': String(deactivating.version) },
            )
            setDeactivating(closeOnly(deactivating))
            await refresh()
          }}
        />
      )}
    </Stack>
  )
}
