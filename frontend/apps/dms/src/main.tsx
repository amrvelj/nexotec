import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { MantineProvider } from '@mantine/core'
import { QueryClientProvider } from '@tanstack/react-query'
import { theme } from '@nexotec/ui-kit'
// WP-6c: the real CSS custom properties every token in the ui-kit resolves
// to (tokens.ts exports `var(--x)` strings, not hex literals) — must be
// mounted globally before anything renders, same reason @mantine/core's
// own stylesheet is imported here rather than per-component.
import '@nexotec/ui-kit/src/tokens.css'
import '@mantine/core/styles.css'
import './index.css'
import { fetchTextsWith, i18nReady } from './i18n'
import { onDemandTexts } from './i18n/bundleLoaders'
import { startRuntimeTranslations } from './i18n/runtimeTranslations'
import App from './App.tsx'
import { OverlayCloseLabel } from './shared/OverlayCloseLabel'
import { NumberRefusals } from './shared/NumberRefusals'
import { createQueryClient } from './api/queryClient'
import { removeMirrorsOfNobody } from './shared/persistedPreferenceStorage'

// Server state (§ Stack Decisions: TanStack Query) — cursor pagination,
// cache, scroll-position restore on back navigation for every list. Its
// freshness default is KAN-993's (api/queryClient.ts).
const queryClient = createQueryClient()

// KAN-1655: layouts and views this browser kept before their keys named a user.
removeMirrorsOfNobody()

// KAN-438: the first paint waits for the start language's bundle, so a user
// whose last language was French or Italian never sees German first. No
// language ships with the app (KAN-992): each one is fetched in parts, the
// start-up texts first and a screen's with the screen, English only when it
// is needed. This file hands the fetches in, because it alone may name the
// language files (bundleLoaders.ts says why).
// KAN-209: and for the platform's published UI strings, fetched beside the
// bundle — one request, revalidated by ETag, and never longer than the
// loader's first-paint budget (the values land when they arrive otherwise).
void fetchTextsWith(onDemandTexts)
const runtimeTranslationsReady = startRuntimeTranslations()
void i18nReady.then(() => runtimeTranslationsReady).then(() => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <MantineProvider theme={theme}>
          <OverlayCloseLabel>
            <NumberRefusals>
              <App />
            </NumberRefusals>
          </OverlayCloseLabel>
        </MantineProvider>
      </QueryClientProvider>
    </StrictMode>,
  )
})
