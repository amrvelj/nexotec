import { Component, Suspense, useContext, type ErrorInfo, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { Button, Center, Stack, Text } from '@mantine/core'
import { useTranslation } from 'react-i18next'
import { PageTitle, PhoneSkeleton, useSetBreadcrumb } from '@nexotec/ui-kit'
import { PageLoading } from '../shared/PageLoading'
import { ChunkLoadError } from './lazyPage'
import { PendingTrailContext } from './pendingTrail'

// KAN-233: the boundary the on-demand screens (lazyPage.ts) render under.

/** An address that ends in a record's id opens a detail screen. */
const RECORD_ADDRESS = /\/[0-9a-f]{8}-[0-9a-f-]{27}$/i

/** What stands in while a screen's chunk is on its way (KAN-946): the page's shape inside the shell, which
 * stays, its breadcrumb named after the sidebar's entry; the technician's phone or a public page outside it. */
function RouteLoading({ fill }: { fill: boolean }) {
  const { t } = useTranslation()
  const { pathname } = useLocation()
  const trail = useContext(PendingTrailContext)
  useSetBreadcrumb(fill ? null : trail)
  if (fill) return <PhoneSkeleton label={t('common.loading')} />
  return <PageLoading shape={RECORD_ADDRESS.test(pathname) ? 'record' : 'list'} />
}

function ChunkLoadFailed({ fill }: { fill: boolean }) {
  const { t } = useTranslation()
  // The screen that failed never set its breadcrumb, so the previous
  // screen's would still be showing above this message.
  useSetBreadcrumb([t('common.chunkLoadError.title')])
  return (
    <Center h={fill ? '100vh' : 240} px="md">
      <Stack align="center" gap="sm" maw={420} role="alert">
        <PageTitle>{t('common.chunkLoadError.title')}</PageTitle>
        <Text size="sm" ta="center">
          {t('common.chunkLoadError.body')}
        </Text>
        <Button onClick={() => window.location.reload()}>{t('common.chunkLoadError.reload')}</Button>
      </Stack>
    </Center>
  )
}

interface BoundaryProps {
  fill: boolean
  children: ReactNode
}

class ChunkLoadBoundary extends Component<BoundaryProps & { resetKey: string }, { error: unknown; failedAt: string | null }> {
  state = { error: null as unknown, failedAt: null as string | null }

  static getDerivedStateFromError(error: unknown) {
    return { error }
  }

  static getDerivedStateFromProps(props: { resetKey: string }, state: { error: unknown; failedAt: string | null }) {
    // A failure belongs to the screen it happened on: on another path the
    // boundary renders its children again (without remounting them).
    if (state.failedAt !== null && state.failedAt !== props.resetKey) return { error: null, failedAt: null }
    if (state.error !== null && state.failedAt === null) return { failedAt: props.resetKey }
    return null
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    if (error instanceof ChunkLoadError) console.error('A screen failed to load:', error.cause, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (error === null) return this.props.children
    // Not a chunk failure: rethrown, so it reaches whatever handled it before.
    if (!(error instanceof ChunkLoadError)) throw error
    return <ChunkLoadFailed fill={this.props.fill} />
  }
}

/** The boundary every lazy screen renders under: the loading state while
 * its chunk loads, the translated reload screen if it cannot. */
export function RouteSuspense({ fill, children }: BoundaryProps) {
  const { pathname } = useLocation()
  return (
    <ChunkLoadBoundary resetKey={pathname} fill={fill}>
      <Suspense fallback={<RouteLoading fill={fill} />}>{children}</Suspense>
    </ChunkLoadBoundary>
  )
}
