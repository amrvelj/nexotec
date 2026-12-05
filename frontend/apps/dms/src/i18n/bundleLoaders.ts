import type { BundleLoaders } from './index'

/** How each language's bundle is fetched: one file per language, none of them
 * start-up code (KAN-438, KAN-992). Imported by the entry alone (main.tsx,
 * which hands it to `fetchTextsWith`) and by tests, never by a screen or by
 * `i18n/index.ts`: this module names the four files by their hashed names, so
 * the file that holds it is renamed with every changed text. In the entry
 * that costs nothing more (chunk-groups.test.ts holds that only the entry
 * names them); anywhere else it renamed 121 of 186 files. */
export const onDemandBundleLoaders: BundleLoaders = {
  de: () => import('./locales/de'),
  fr: () => import('./locales/fr'),
  it: () => import('./locales/it'),
  en: () => import('./locales/en'),
}
