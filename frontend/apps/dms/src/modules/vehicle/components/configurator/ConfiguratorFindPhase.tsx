import { Alert, Button, Group, SegmentedControl, Stack, Text, Title } from '@mantine/core'
import { PencilRuler } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { StickyActionFooter } from '@nexotec/ui-kit'
import { CatalogueBrowseGrid } from '../catalogue/CatalogueBrowseGrid'
import { IdentificationPanel, type IdentifiedStart } from './IdentificationPanel'
import { configuratorModeOptions, type ConfiguratorMode } from '../../configurationOptions'
import type { CatalogueVariantRead, ConfigurationRead } from '../../../../api/types'

export interface ConfiguratorFindPhaseProps {
  allowedModes: ConfiguratorMode[]
  mode: ConfiguratorMode
  setMode: (mode: ConfiguratorMode) => void
  error: string | null
  startFromIdentification: (start: IdentifiedStart) => void
  onReuse: (configuration: ConfigurationRead) => void
  setVinInput: (query: string) => void
  identificationPrefill: string
  /** Absent when the host takes no manual configuration (KAN-862). */
  startManual?: () => void
  startFromVariant: (variant: CatalogueVariantRead) => void
  onClose: () => void
  /** KAN-1263: leave the take-in for somewhere else (a link out of the phase) by the overlay's own
   * rule: asked first when something was typed (KAN-1286), then `then` runs. */
  leaveTo: (then: () => void) => void
  /** The host's way on without a configuration (KAN-1208), the bar's outline button. */
  skipConfigurator?: { label: string; onClick: () => void }
}

/** Phase 1 of `ConfiguratorOverlay`: find the car (identify, browse, or start
 * a manual configuration). State and handlers stay in the overlay. */
export function ConfiguratorFindPhase({
  allowedModes,
  mode,
  setMode,
  error,
  startFromIdentification,
  onReuse,
  setVinInput,
  identificationPrefill,
  startManual,
  startFromVariant,
  onClose,
  skipConfigurator,
}: ConfiguratorFindPhaseProps) {
  const { t } = useTranslation()
  return (
    // ADR-378: the same process as phase 2, so its way out sits in the same bar, at the left
    // (KAN-1208); finding the car is no act of its own, so the bar has no main action here. A host that lets the
    // user go on without a configuration puts that step in the bar's outline slot (Anto, 21.12.2026).
    <Stack gap="lg" p="xl" maw={1100} mx="auto" w="100%" style={{ minHeight: '100%', flex: '1 1 auto' }}>
      <Title order={3}>{t('configurator.find.title')}</Title>

      {allowedModes.length > 1 && (
        <Group gap="xs">
          <Text size="sm" fw={500}>
            {t('configurator.mode.label')}
          </Text>
          <SegmentedControl
            size="xs"
            data={configuratorModeOptions(t).filter((o) => allowedModes.includes(o.value))}
            value={mode}
            onChange={(v) => setMode(v as ConfiguratorMode)}
            aria-label={t('configurator.mode.label')}
          />
        </Group>
      )}

      {error && <Alert color="red">{error}</Alert>}

      <IdentificationPanel
        allowedModes={allowedModes}
        onStart={startFromIdentification}
        onReuse={onReuse}
        onQueryChange={setVinInput}
        initialQuery={identificationPrefill}
      />

      {startManual && (
        <Group>
          <Button
            variant="light"
            leftSection={<PencilRuler size={16} />}
            onClick={startManual}
          >
            {t('configurator.find.manual')}
          </Button>
        </Group>
      )}

      <Text fw={600} size="sm">
        {t('configurator.find.browse')}
      </Text>
      <CatalogueBrowseGrid mode={mode} onSelectVariant={startFromVariant} />

      <StickyActionFooter
        exitAction={
          <Button variant="subtle" onClick={onClose}>
            {t('common.cancel')}
          </Button>
        }
        nextAction={skipConfigurator}
      />
    </Stack>
  )
}
