import { useState } from 'react'
import { Alert, Button, Group, Select, Stack } from '@mantine/core'
import { CalendarX, UserPlus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Badge as KitBadge, CatalogueMatchBadge, FieldLabel, InlineEditField, KeyValueRow, OverviewCard, Picker, purple, RowMenu, OverlayContent, useOverlay } from '@nexotec/ui-kit'
import { useInlineEditRefusal } from '../../../../shared/useInlineEditRefusal'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { isStaleVersion, noAnswerText } from '../../../../shared/apiRefusal'
import { formatDate, formatDateOnly, formatStammnummer } from '../../../../shared/format'
import { inlineDateEditor } from '../../../../shared/inlineDateEditor'
import { vehiclePartyRefusalMessage } from '../../../../shared/partyAllocationRefusal'
import { isPlannedNeverStarted, isUpcoming } from '../../../../shared/partyPeriod'
import { ContactDetailContent } from '../../../contact'
import type {
  VehicleMdmRead,
  VehiclePartyAllocationRead,
  VehiclePartyRole,
  VehicleStockItemLink,
} from '../../../../api/types'

interface IdentityTabProps {
  vehicle: VehicleMdmRead
  /** `vehicle_mdm`: without it the fields are plain text and nobody is allocated here (KAN-1649). */
  canWrite?: boolean
  parties: VehiclePartyAllocationRead[]
  formerParties: VehiclePartyAllocationRead[]
  onSaveField: (patch: Record<string, unknown>) => Promise<void>
  onReload: () => void
  onAllocate: (contactId: string, role: VehiclePartyRole) => Promise<void>
  /** The contact picker's open state, owned by the page: the header's
   * «Allocate to contact» opens it too (KAN-468). */
  allocating: boolean
  onAllocatingChange: (open: boolean) => void
  contactCandidates: { id: string; label: string; sublabel?: string }[]
  contactSearch: string
  onContactSearchChange: (q: string) => void
  /** U-11: fired when a contact overlay opened from a party row closes. */
  onContactOverlayClose: () => void
  /** KAN-583 (ruling 2A): «Eintrag beenden» in each party row's menu — ends a
   * current entry now, cancels a planned one. Offered only when the session
   * may write vehicle links (KAN-430). */
  canEndEntry?: boolean
  onEndEntry?: (party: VehiclePartyAllocationRead) => Promise<void>
  /** KAN-667 (Anto, 2026-11-13, option A): the stock car of the session's own
   * Betrieb that holds this record, or null. While there is one, the VIN is
   * read-only here: it is corrected on that car with «VIN korrigieren». */
  stockItem?: VehicleStockItemLink | null
  /** Opens that stock car at its «VIN korrigieren»; absent without the Stock
   * module (the VIN is then read-only with its hint, and no link). */
  onCorrectVinInStock?: () => void
}

const ROLES: VehiclePartyRole[] = ['owner', 'keeper', 'driver']

const PARTY_LINK_STYLE = { color: purple[6], background: 'none', border: 'none', cursor: 'pointer', padding: 0, textDecoration: 'underline' } as const

/**
 * FR-V-15: identity fields are editable ONLY here — inline, per the
 * "editing one value on a record already on screen is inline" rule.
 * FR-V-05/ADR-064: the "Allocate to contact" affordance is the vehicle-
 * side half of the one shared dialog (the contact-side half lives on
 * Contact 360's own Vehicles tab) — both call the same
 * app.contact.public.allocate_vehicle_party under the hood.
 */
export function IdentityTab({
  vehicle,
  canWrite = true,
  parties,
  formerParties,
  onSaveField,
  onReload,
  onAllocate,
  allocating,
  onAllocatingChange: setAllocating,
  contactCandidates,
  contactSearch,
  onContactSearchChange,
  onContactOverlayClose,
  canEndEntry = false,
  onEndEntry,
  stockItem = null,
  onCorrectVinInStock,
}: IdentityTabProps) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [allocationSaving, setAllocationSaving] = useState(false)
  const [allocationError, setAllocationError] = useState<string | null>(null)
  const [role, setRole] = useState<VehiclePartyRole>('owner')
  const [showFormer, setShowFormer] = useState(false)
  const [endingId, setEndingId] = useState<string | null>(null)
  const [endError, setEndError] = useState<string | null>(null)
  const { describeError, reloadLabel } = useInlineEditRefusal()

  const endEntry = async (party: VehiclePartyAllocationRead) => {
    if (!onEndEntry || endingId) return
    setEndingId(party.id)
    setEndError(null)
    try {
      await onEndEntry(party)
    } catch (err) {
      setEndError(noAnswerText(t, err) ?? t('vehicleDetail.parties.endEntryError'))
    } finally {
      setEndingId(null)
    }
  }

  // KAN-644 (Anto, 2026-11-12, A): one current holder per role; a holder
  // whose start is still to come is listed after them as upcoming.
  const currentParties = parties.filter((p) => !isUpcoming(p))
  const upcomingParties = parties.filter((p) => isUpcoming(p))
  const partyMenu = (p: VehiclePartyAllocationRead) =>
    canEndEntry && onEndEntry ? (
      <RowMenu
        ariaLabel={t('vehicleDetail.parties.entryMenu')}
        groups={{
          destructive: [
            {
              label: t('vehicleDetail.parties.endEntry'),
              icon: <CalendarX size={16} />,
              onClick: () => void endEntry(p),
              disabled: endingId === p.id,
            },
          ],
        }}
      />
    ) : null
  const overlay = useOverlay()

  // KAN-269 (ADR-035): a failed allocation leaves the picker open with the
  // chosen role and search, says why, and stops showing it as busy — the
  // retry (same contact, same role) reuses its Idempotency-Key.
  const allocate = async (contactId: string) => {
    if (allocationSaving) return
    setAllocationSaving(true)
    setAllocationError(null)
    try {
      await onAllocate(contactId, role)
      setAllocating(false)
    } catch (err) {
      // KAN-389: said in the user's language, as the contact's Link vehicle
      // dialog says it (KAN-369) — never the API's English message.
      setAllocationError(vehiclePartyRefusalMessage(t, err, 'vehicleDetail.parties.allocateError'))
    } finally {
      setAllocationSaving(false)
    }
  }

  const closeAllocation = () => {
    setAllocating(false)
    setAllocationError(null)
  }

  // KAN-140: the holder's name, never the raw contact id (an internal id
  // is never user-visible text). displayName is optional on the contract,
  // so a row without one falls back to a translated label, not the UUID.
  const partyLabel = (p: VehiclePartyAllocationRead) => p.displayName || t('vehicleDetail.parties.unnamedContact')

  // § ADR-059 — "opening a record from inside a process renders it as an
  // overlay on top, not a navigation." Working on a vehicle's party
  // allocation and needing to check the contact behind a raw id is
  // exactly that process — this used to just print the id as plain text.
  // U-11 (KAN-140): the party rows show the holder's name, and the
  // overlaid Contact 360 can edit it inline — so closing the overlay hands
  // back to the page to refetch the party roles, or the card keeps the old
  // name until something unrelated refetches it.
  const openContactOverlay = (contactId: string) => {
    overlay.push({
      key: `contact-overlay-${contactId}`,
      content: <OverlayContent><ContactDetailContent contactId={contactId} embedded /></OverlayContent>,
      onClose: onContactOverlayClose,
    })
  }

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 }}>
      <OverviewCard title={t('vehicleDetail.identity.title')}>
        <KeyValueRow label={t('vehicleDetail.identity.vin')}>
          {stockItem ? (
            // KAN-667: a car the Betrieb holds in stock keeps its VIN here — a
            // change here alone would leave the stock item on the old one.
            // The server refuses it too (409 vin_change_needs_vin_correction).
            <Stack gap={4} align="flex-start">
              <FieldLabel
                label={<span data-testid="vin-read-only" style={{ fontFamily: 'monospace' }}>{vehicle.vin}</span>}
                hint={t('vehicleDetail.identity.vinHeldInStock')}
                labels={{ icon: t('common.fieldHintIcon') }}
              />
              {onCorrectVinInStock && (
                <button type="button" style={PARTY_LINK_STYLE} onClick={onCorrectVinInStock}>
                  {stockItem.stockNumber
                    ? t('vehicleDetail.identity.correctVinInStock', { stockNumber: stockItem.stockNumber })
                    : t('vehicleDetail.identity.correctVinInStockUnnumbered')}
                </button>
              )}
            </Stack>
          ) : (
            <InlineEditField
              value={vehicle.vin}
              disabled={!canWrite}
              emptyLabel={t('common.notSet')}
              editLabel={t('common.editField', { field: t('vehicleDetail.identity.vin') })}
              onSave={(v) => onSaveField({ vin: v.toUpperCase() })}
              describeError={describeError}
              isConflict={isStaleVersion}
              onReload={onReload}
              reloadLabel={reloadLabel}
            />
          )}
        </KeyValueRow>
        <KeyValueRow label={t('vehicleDetail.identity.vehicleNumber')}>
          <span style={{ fontFamily: 'monospace' }}>{vehicle.vehicleNumber}</span>
        </KeyValueRow>
        <KeyValueRow label={t('vehicleDetail.identity.stammnummer')}>
          <InlineEditField
            value={formatStammnummer(vehicle.stammnummer ?? '')}
            editValue={vehicle.stammnummer ?? ''}
            isEmpty={!vehicle.stammnummer}
            disabled={!canWrite}
            emptyLabel={t('common.notSet')}
            editLabel={t('common.editField', { field: t('vehicleDetail.identity.stammnummer') })}
            onSave={(v) => onSaveField({ stammnummer: v || null })}
            describeError={describeError}
            isConflict={isStaleVersion}
            onReload={onReload}
            reloadLabel={reloadLabel}
          />
        </KeyValueRow>
        <KeyValueRow label={t('vehicleDetail.identity.typeApprovalNumber')}>
          <InlineEditField
            value={vehicle.typeApprovalNumber ?? ''}
            isEmpty={!vehicle.typeApprovalNumber}
            disabled={!canWrite}
            emptyLabel={t('common.notSet')}
            editLabel={t('common.editField', { field: t('vehicleDetail.identity.typeApprovalNumber') })}
            onSave={(v) => onSaveField({ typeApprovalNumber: v || null })}
            describeError={describeError}
            isConflict={isStaleVersion}
            onReload={onReload}
            reloadLabel={reloadLabel}
          />
        </KeyValueRow>
        <KeyValueRow label={t('vehicleDetail.identity.firstRegistrationDate')}>
          <InlineEditField
            value={vehicle.firstRegistrationDate ? formatDateOnly(vehicle.firstRegistrationDate, locale) : ''}
            editValue={vehicle.firstRegistrationDate ?? ''}
            isEmpty={!vehicle.firstRegistrationDate}
            disabled={!canWrite}
            emptyLabel={t('common.notSet')}
            editLabel={t('common.editField', { field: t('vehicleDetail.identity.firstRegistrationDate') })}
            onSave={(v) => onSaveField({ firstRegistrationDate: v || null })}
            renderEditor={inlineDateEditor(t('vehicleDetail.identity.firstRegistrationDate'))}
            describeError={describeError}
            isConflict={isStaleVersion}
            onReload={onReload}
            reloadLabel={reloadLabel}
          />
        </KeyValueRow>
        <KeyValueRow label={t('vehicleDetail.identity.matchStatus')}>
          <CatalogueMatchBadge
            status={vehicle.catalogueMatchStatus}
            label={t(`vehiclesList.matchStatus.${vehicle.catalogueMatchStatus}`)}
          />
        </KeyValueRow>
      </OverviewCard>

      <OverviewCard title={t('vehicleDetail.parties.title')}>
        <Stack gap="xs">
          {parties.length === 0 && <span style={{ fontStyle: 'italic', color: 'var(--mantine-color-gray-5)' }}>{t('vehicleDetail.parties.none')}</span>}
          {[...currentParties, ...upcomingParties].map((p) => (
            <Group key={p.id} justify="space-between" wrap="nowrap">
              <Group gap={6}>
                {/* KAN-947: a role is a type — the kit's purple pill (§ Badges and Status). */}
                <KitBadge tone="purple">{t(`vehicleDetail.parties.role.${p.role}`)}</KitBadge>
                {isUpcoming(p) && (
                  <KitBadge tone="informational">
                    {t('vehicleDetail.parties.upcoming', { date: formatDate(p.effectiveFrom, locale) })}
                  </KitBadge>
                )}
              </Group>
              <Group gap={4} wrap="nowrap">
                <button
                  type="button"
                  onClick={() => openContactOverlay(p.contactId)}
                  style={PARTY_LINK_STYLE}
                >
                  {partyLabel(p)}
                </button>
                {partyMenu(p)}
              </Group>
            </Group>
          ))}
          {endError && (
            <Alert color="red" role="alert">
              {endError}
            </Alert>
          )}

          {canWrite && !allocating && (
            <Button size="xs" variant="light" leftSection={<UserPlus size={14} />} onClick={() => setAllocating(true)}>
              {t('vehicleDetail.parties.allocate')}
            </Button>
          )}

          {canWrite && allocating && (
            <Stack gap="xs">
              <Select
                label={t('vehicleDetail.parties.roleLabel')}
                data={ROLES.map((r) => ({ value: r, label: t(`vehicleDetail.parties.role.${r}`) }))}
                value={role}
                onChange={(v) => setRole((v as VehiclePartyRole) ?? 'owner')}
              />
              <Picker
                rows={contactCandidates}
                query={contactSearch}
                onQueryChange={onContactSearchChange}
                onSelect={(row) => void allocate(row.id)}
                loading={allocationSaving}
                placeholder={t('vehicleDetail.parties.searchContact')}
                emptyLabel={t('vehicleDetail.parties.noContacts')}
                promptLabel={t('common.typeToSearch')}
              />
              {allocationError && (
                <Alert color="red" role="alert">
                  {allocationError}
                </Alert>
              )}
              <Button variant="default" size="xs" onClick={closeAllocation}>
                {t('common.cancel')}
              </Button>
            </Stack>
          )}

          {formerParties.length > 0 && (
            <>
              <Button variant="subtle" size="xs" onClick={() => setShowFormer((s) => !s)}>
                {showFormer ? t('vehicleDetail.parties.hideFormer') : t('vehicleDetail.parties.showFormer')}
              </Button>
              {showFormer &&
                formerParties.map((p) => (
                  <Group key={p.id} justify="space-between" style={{ opacity: 0.6 }}>
                    <Group gap={6}>
                      <KitBadge tone="slate">{t(`vehicleDetail.parties.role.${p.role}`)}</KitBadge>
                      {isPlannedNeverStarted(p) && <KitBadge tone="slate">{t('vehicleDetail.parties.plannedNeverStarted')}</KitBadge>}
                    </Group>
                    <button
                      type="button"
                      onClick={() => openContactOverlay(p.contactId)}
                      style={PARTY_LINK_STYLE}
                    >
                      {partyLabel(p)}
                    </button>
                  </Group>
                ))}
            </>
          )}
        </Stack>
      </OverviewCard>
    </div>
  )
}
