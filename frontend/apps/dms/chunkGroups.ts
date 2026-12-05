import type { Rolldown } from 'vite'

// KAN-991 (ADR-280) — the code every visit loads, in files by kind.
//
// Left to itself the bundler cuts one file for every distinct set of screens
// that share a module: 242 files in December 2026, 119 of them under 1.5 kB
// (one lucide icon each, or one small hook), and 61 JS requests before the
// sign-in screen shows. These groups name where the code the entry reaches
// goes instead:
//
//   react   React itself.
//   icons   Every lucide icon the app uses, one file (39 kB, about 150 icons).
//           A file per icon costs more in request overhead than the icon.
//   vendor  The other dependencies the entry reaches (Mantine, TanStack,
//           i18next, the router).
//   locale  The English texts, which the entry imports as the fallback
//           language (KAN-992 is about loading less of them).
//   shared  The app's and the UI kit's own code that the entry reaches and
//           at least one lazily loaded screen uses too.
//
// What only the entry uses (the router with its route table, the shell, the
// sign-in screen) stays in the entry file, and nothing imports that file.
// This is why `shared` asks for a second user (`minShareCount: 2`): without
// it the bundler merges the group into the entry, every screen's file then
// imports the entry by its hashed name, the entry is renamed whenever any
// screen changes (it holds each screen's file name), and so one edited screen
// renamed 119 of 162 files. With it, an edited screen renames two.
//
// A file name carries a hash of the file's content, and a file names the
// files it imports. So a change inside `shared`, `locale` or `vendor` still
// renames every file that imports it, 120 or more of 166, much as before this
// change. The three change more often than their names suggest:
//
//   vendor  when a dependency is updated, and also when any code, a lazily
//           loaded screen included, starts using a part of a start-up
//           dependency that nothing used before. Measured with one screen
//           using seven more exports of @tanstack/react-query: 139 of 167
//           files renamed (1,750 kB), against 89 of 243 (1,311 kB) before
//           this change. This case got worse.
//   shared  when its code is edited, and when a screen starts using an app
//           module that only the entry used so far: 120 of 166 files
//           (1,252 kB), against 216 of 241 (2,285 kB) before. This case got
//           better.
//   locale  with every English text.
//
// `react` and `icons` change with their package, and `icons` when the app
// uses a new icon. The cure for all of it is to take the hashed names out of
// the files (an import map), which the bundler offers as an experimental
// option only: KAN-1020.
//
// `$initial` marks a module the entry reaches through static imports. Only
// `react` and `icons` go without it, because both are loaded whole at start.
// No group may capture code that only lazily loaded screens use: a screen's
// own modules and the modules screens share among themselves keep the
// bundler's own chunking, so opening a screen fetches what that screen needs
// and nothing else (KAN-233). A catch-all group for those was measured and
// rejected: it made 45 of 71 screens fetch more, some by 100 kB.
//
// chunk-groups.test.ts holds the declaration and builds the app to hold the
// result.
export const REACT = /node_modules[\\/](react|react-dom|scheduler)[\\/]/
export const ICONS = /node_modules[\\/]lucide-react[\\/]/
export const DEPENDENCY = /node_modules[\\/]/
export const LOCALE = /[\\/]src[\\/]i18n[\\/]locales[\\/]/

export const CHUNK_GROUPS: Rolldown.CodeSplittingGroup[] = [
  { name: 'react', test: REACT, priority: 5 },
  { name: 'icons', test: ICONS, priority: 4 },
  { name: 'vendor', test: DEPENDENCY, tags: ['$initial'], priority: 3 },
  { name: 'locale', test: LOCALE, tags: ['$initial'], priority: 2 },
  { name: 'shared', tags: ['$initial'], minShareCount: 2, priority: 1 },
]
