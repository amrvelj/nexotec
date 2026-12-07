// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { testTheme } from '../../../test/testTheme'
import i18n from '../../../i18n'
import { AgeingDot } from './AgeingDot'

afterEach(async () => {
  await i18n.changeLanguage('de')
})

// KAN-1055: the grid's «Standtage-Ampel» and the detail's «Standtage» render one dot, named by its
// bucket in the UI language — never the raw code.
describe('AgeingDot', () => {
  it.each(['green', 'amber', 'red'] as const)('names %s by its translated bucket', (bucket) => {
    render(
      <MantineProvider theme={testTheme} env="test">
        <AgeingDot bucket={bucket} />
      </MantineProvider>,
    )
    const dot = screen.getByRole('img', { name: i18n.t(`stockEnums.ageingBucket.${bucket}`) })
    expect(dot).toHaveAttribute('data-bucket', bucket)
    expect(dot.getAttribute('aria-label')).not.toBe(bucket)
  })

  it('follows the UI language', async () => {
    await i18n.changeLanguage('fr')
    render(
      <MantineProvider theme={testTheme} env="test">
        <AgeingDot bucket="red" />
      </MantineProvider>,
    )
    expect(screen.getByRole('img', { name: i18n.t('stockEnums.ageingBucket.red') })).toBeInTheDocument()
    expect(i18n.t('stockEnums.ageingBucket.red')).not.toBe(i18n.t('stockEnums.ageingBucket.red', { lng: 'de' }))
  })
})
