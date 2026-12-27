import { StrictMode, useEffect, type ReactElement } from 'react'
import { render, type RenderResult } from '@testing-library/react'
import { MantineProvider } from '@mantine/core'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AuthProvider } from '../auth/AuthContext'
import { UiPreferencesProvider } from '../shared/UiPreferencesContext'
import { CommissioningProvider } from '../shared/commissioning/CommissioningProvider'
import '../i18n'
import { OverlayCloseLabel } from '../shared/OverlayCloseLabel'
import { NumberRefusals } from '../shared/NumberRefusals'
import { TranslatedOverlayProvider } from './TranslatedOverlayProvider'
import { testTheme } from './testTheme'
import { DEFAULT_STALE_TIME_MS, staleOnWrite } from '../api/queryClient'

export interface RenderOptions {
  /** Initial entry for the MemoryRouter — this IS the "pasted URL". */
  route?: string
  /** The router state that entry carries (a list's row menu opening a record at an action). */
  routeState?: unknown
  queryClient?: QueryClient
  /** Mount under a root `<StrictMode>`, as `main.tsx` does, so React runs a
   * mounting component's effects twice, as in development. A `<StrictMode>`
   * passed inside `ui` did not double-run them here. */
  strictMode?: boolean
}

/** KAN-993: the harness's client marks its cache stale on every accepted
 * write, as the app's does; the subscription ends when the test unmounts. */
function StaleOnWrite({ client }: { client: QueryClient }) {
  useEffect(() => staleOnWrite(client), [client])
  return null
}

export interface RenderWithProvidersResult extends RenderResult {
  queryClient: QueryClient
}

/**
 * Mounts `ui` under the same provider stack DmsShell gives every screen:
 * Mantine, TanStack Query, the router, auth, the shared UI-preference
 * scope, and the ADR-059 overlay stack. No screen is stubbed — a test
 * passes the real page (or a real `<Routes>`), and `installFakeBackend`
 * supplies the data.
 *
 * `withCssVariables={false}` (KAN-325): vitest loads no stylesheet, so the
 * 11 KB of `--mantine-*` variables the provider would inject style nothing
 * here — but jsdom parsed them on every mount (~0.25 s a render) and
 * matched them on every `getComputedStyle`, which every `*ByRole` query
 * makes per candidate for its visibility check. Nothing a test can observe
 * changes: the variables are read by Mantine's CSS, never by its JS.
 */
export function renderWithProviders(ui: ReactElement, options: RenderOptions = {}): RenderWithProvidersResult {
  const queryClient =
    options.queryClient ??
    new QueryClient({
      defaultOptions: {
        // KAN-993: the app's own freshness, so a render test sees what a user
        // sees — an edit shows because its mutation invalidates, never
        // because the harness refetches everything on every mount.
        queries: { retry: false, gcTime: 0, staleTime: DEFAULT_STALE_TIME_MS },
        mutations: { retry: false },
      },
    })

  const tree = (
    <MantineProvider theme={testTheme} env="test" withCssVariables={false} withGlobalClasses={false}>
      <OverlayCloseLabel>
      <NumberRefusals>
      <QueryClientProvider client={queryClient}>
        <StaleOnWrite client={queryClient} />
        <MemoryRouter initialEntries={[options.routeState === undefined ? (options.route ?? '/') : { pathname: options.route ?? '/', state: options.routeState }]}>
          <AuthProvider>
            <CommissioningProvider>
              <UiPreferencesProvider>
                <TranslatedOverlayProvider>{ui}</TranslatedOverlayProvider>
              </UiPreferencesProvider>
            </CommissioningProvider>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>
      </NumberRefusals>
      </OverlayCloseLabel>
    </MantineProvider>
  )
  const result = render(options.strictMode ? <StrictMode>{tree}</StrictMode> : tree)

  return Object.assign(result, { queryClient })
}
