import { Group, Paper, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { Badge } from '@nexotec/ui-kit'
import type { BillingPackageVersionRead } from '../../../../api/types'
import { toSwissLocale, type SupportedLanguage } from '../../../../i18n'
import { formatCurrencyChf, formatDateOnly, formatKilometres } from '../../../../shared/format'
import { clockDateTime } from '../../phone/workshopTime'
import { decimal } from '../../serviceOrderOptions'
import { addressLine } from './billingText'

/**
 * KAN-964 criterion 7 (ADR-278 (4), check 54): what a version kept at «Rechnungsbereit» — the date
 * of the work, the invoice recipient with the address then (billing, else domicile, else «keine
 * Adresse») and the car (plate, VIN, the order's latest mileage reading then; KAN-964 D4 = A). A
 * version made before says these were not recorded yet.
 */
function PackageContents({ version, locale }: { version: BillingPackageVersionRead; locale: string }) {
  const { t } = useTranslation()
  if (version.workDate == null) {
    return (
      <Text size="xs" c="dimmed" data-testid="billing-version-not-recorded">
        {t('serviceOrderBilling.versions.notRecorded')}
      </Text>
    )
  }
  const address = version.invoiceRecipientAddress
  return (
    <Stack gap={0} data-testid="billing-version-contents">
      <Text size="xs">{t('serviceOrderBilling.versions.workDate', { date: formatDateOnly(version.workDate, locale) })}</Text>
      <Text size="xs">
        {t('serviceOrderBilling.versions.recipient', {
          name: version.invoiceRecipientLabel,
          address: address
            ? `${addressLine(address)} (${t(`serviceOrderBilling.versions.addressKind.${address.kind}`)})`
            : t('serviceOrderBilling.versions.noAddress'),
        })}
      </Text>
      <Text size="xs">
        {t('serviceOrderBilling.versions.car', {
          plate: !version.vehiclePlateRecorded
            ? t('serviceOrderBilling.versions.plateNotRecorded')
            : (version.vehiclePlate ?? t('serviceOrderBilling.versions.noPlate')),
          vin: version.vehicleVin ?? '—',
          mileage: version.vehicleMileage != null ? formatKilometres(version.vehicleMileage) : '—',
        })}
      </Text>
    </Stack>
  )
}

/**
 * KAN-964 (ruling 207, check 53): every version of the package, oldest first — when and by whom it
 * was made, its total, and, for a version taken back, who took it back, when and why; a version
 * Finance invoiced says so. Earlier versions stay visible (ADR-278 (5)).
 */
export function PackageVersions({ versions }: { versions: BillingPackageVersionRead[] }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  return (
    <Paper withBorder radius="md" p="lg" data-testid="billing-versions">
      <Text fw={600} mb="xs">
        {t('serviceOrderBilling.versions.title')}
      </Text>
      <Stack gap={6}>
        {versions.map((version) => (
          <Stack key={version.packageId} gap={0} data-testid="billing-version">
            <Group gap="xs">
              <Text size="sm" fw={600}>
                {t('serviceOrderBilling.versions.version', { version: version.version })}
              </Text>
              <Text size="sm">
                {t('serviceOrderBilling.versions.made', {
                  when: clockDateTime(version.madeAt, locale),
                  by: version.madeByLabel ?? '—',
                  total: formatCurrencyChf(decimal(version.roundedTotal)),
                })}
              </Text>
              {version.takenBack && <Badge tone="slate">{t('serviceOrderBilling.versions.takenBackBadge')}</Badge>}
              {version.invoiced && <Badge tone="success">{t('serviceOrderBilling.versions.invoiced')}</Badge>}
            </Group>
            <PackageContents version={version} locale={locale} />
            {version.takenBack && (
              <Text size="xs" c="dimmed" data-testid="billing-version-taken-back">
                {t('serviceOrderBilling.versions.takenBack', {
                  by: version.takenBack.takenBackByLabel,
                  when: clockDateTime(version.takenBack.takenBackAt, locale),
                  reason: version.takenBack.reason,
                })}
              </Text>
            )}
          </Stack>
        ))}
      </Stack>
    </Paper>
  )
}
