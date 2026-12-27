import { useEffect, useState } from 'react'
import { Card, Group, Image, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { toSwissLocale, type SupportedLanguage } from '../../../i18n'
import { formatDateTime, formatNumber } from '../../../shared/format'
import type { KeptSample } from './store'

/** Bytes as megabytes with one decimal, for the sentences that name the unit. */
export const megabytes = (bytes: number) => formatNumber(Math.round(bytes / 1e5) / 10)

/** One sample as the phone holds it now (KAN-1777): its pictures are read back from the store. */
export function KeptSampleCard({ sample }: { sample: KeptSample }) {
  const { t, i18n } = useTranslation()
  const locale = toSwissLocale(i18n.language as SupportedLanguage)
  const [pictures, setPictures] = useState<{ name: string; url: string }[]>([])
  useEffect(() => {
    const shown = sample.parts
      .filter(({ type }) => type.startsWith('image/'))
      .map(({ name, bytes, type }) => ({ name, url: URL.createObjectURL(new Blob([bytes], { type })) }))
    setPictures(shown)
    return () => shown.forEach(({ url }) => URL.revokeObjectURL(url))
  }, [sample])

  const { sent, damaged, parts } = sample
  const photos = parts.filter(({ name }) => name.startsWith('photo-')).length
  const signatures = parts.filter(({ name }) => name.endsWith('-signature')).length
  const size = megabytes(parts.reduce((sum, { bytes }) => sum + bytes.byteLength, 0))
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Text fw={600}>{t('handoverTrial.kept.savedAt', { at: formatDateTime(sample.savedAt, locale) })}</Text>
        <Text size="sm">{t('handoverTrial.kept.content', { photos, signatures, size })}</Text>
        <Group gap="xs">
          {pictures.map(({ name, url }) => (
            <Image key={name} src={url} alt={name} h={64} w="auto" fit="contain" radius="sm" />
          ))}
        </Group>
        <Text size="sm">
          {damaged.length === 0
            ? t('handoverTrial.kept.intact')
            : t('handoverTrial.kept.damaged', { parts: damaged.join(', ') })}
        </Text>
        {sent ? (
          <>
            <Text size="sm" fw={600}>{t('handoverTrial.kept.sent', { at: formatDateTime(sent.receivedAt, locale) })}</Text>
            <Text size="sm">{t(sent.hashesAgree ? 'handoverTrial.kept.agree' : 'handoverTrial.kept.disagree')}</Text>
            <Text size="sm">{t(`handoverTrial.kept.by.${sent.by}`)}</Text>
            <Text size="sm">{t(sent.savedInThisLoad ? 'handoverTrial.kept.stayedOpen' : 'handoverTrial.kept.reopened')}</Text>
            <Text size="sm">{t('handoverTrial.kept.onServer', { samples: sent.sampleCount })}</Text>
          </>
        ) : (
          <Text size="sm" fw={600}>{t('handoverTrial.kept.waiting')}</Text>
        )}
      </Stack>
    </Card>
  )
}
