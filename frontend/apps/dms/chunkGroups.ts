import type { Rolldown } from 'vite'

// KAN-991 — what the browser fetches before the sign-in screen, by kind.
//
// Left to itself the bundler cuts one file for every distinct set of screens
// that share a module: 241 files, 118 of them under 1.5 kB (one lucide icon
// each, or one small hook), and 60 of them fetched before the sign-in screen
// shows. These groups name where the code every visit loads goes instead:
//
//   react   React itself. Changes only when the dependency is updated.
//   icons   Every lucide icon the app uses, one file (39 kB). An icon is
//           300 bytes; a file of its own costs more in request overhead.
//   vendor  The other dependencies the entry needs (Mantine, TanStack,
//           i18next, the router). Changes only when a dependency does.
//   start   The app's own code the entry needs; the bundler merges it into
//           the entry file. Changes with every release.
//
// With the year-long cache on /assets (KAN-990) a release re-downloads
// `start` and nothing else of these.
//
// `$initial` marks a module the entry reaches through static imports. Only
// `react` and `icons` go without it, because both are loaded whole at start.
// No group may capture code that only lazily loaded screens use: a screen's
// own modules and the modules screens share keep the bundler's own chunking,
// so opening a screen fetches what that screen needs and nothing else
// (KAN-233). A catch-all group for shared modules was measured and rejected:
// it made 45 of 71 screens fetch more, some by 100 kB.
// chunk-groups.test.ts holds the patterns and that rule.
export const REACT = /node_modules[\\/](react|react-dom|scheduler)[\\/]/
export const ICONS = /node_modules[\\/]lucide-react[\\/]/
export const DEPENDENCY = /node_modules[\\/]/

export const CHUNK_GROUPS: Rolldown.CodeSplittingGroup[] = [
  { name: 'react', test: REACT, priority: 4 },
  { name: 'icons', test: ICONS, priority: 3 },
  { name: 'vendor', test: DEPENDENCY, tags: ['$initial'], priority: 2 },
  { name: 'start', tags: ['$initial'], priority: 1 },
]
