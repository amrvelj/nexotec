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
//   icons   The lucide icons that the entry and at least one lazily loaded
//           screen use, with lucide's own core, one file (17 kB).
//   vendor  The other dependencies the entry reaches (Mantine, TanStack,
//           i18next, the router).
//   shared  The app's and the UI kit's own code that the entry reaches and
//           at least one lazily loaded screen uses too.
//
// The texts are in no group: no language is start-up code. Each of the four
// is a few files of its own (its parts, src/i18n/textParts.json) that
// `src/i18n` fetches when they are needed (KAN-438, KAN-992, ADR-293),
// English included, which was a fifth group here (`locale`, 268 kB) while the
// entry imported it as the fallback language.
//
// What only the entry uses (the router with its route table, the shell and
// the icons only the shell shows, the sign-in screen) stays in the entry
// file, and nothing imports that file. `shared` and `icons` each ask for a
// second user (`minShareCount: 2`), for two different reasons:
//
//   shared  Without it the bundler merges the group into the entry. Every
//           screen's file then imports the entry by its hashed name, the
//           entry is renamed whenever any screen changes (it holds each
//           screen's file name), and so one edited screen renamed 119 of
//           162 files. With it, an edited screen renames two.
//   icons   Without it the icons only the shell shows sit in `icons` too,
//           and a new icon in the shell renames every file that imports
//           `icons`: 143 of 186 (1,300 kB). With it that icon goes into the
//           entry, and one file is renamed. For the same reason `vendor`
//           never takes lucide.
//
// `$initial` marks a module the entry reaches through static imports. Only
// `react` goes without it, because React is loaded whole at start. No group
// may capture code that only lazily loaded screens use: a screen's own
// modules, the icons only screens use and the modules screens share among
// themselves keep the bundler's own chunking, so opening a screen fetches
// what that screen needs and nothing else (KAN-233). Two wider groups were
// measured and rejected:
//   - every icon the app uses in one file: 20 files fewer, but a screen that
//     starts using a new icon then renamed 123 of 166 files (1,296 kB to
//     download again; without any grouping: 2 files);
//   - a catch-all for the modules screens share: 45 of 71 screens fetched
//     more, some by 100 kB.
// Taking the UI kit's grids out of the start-up files was measured too and
// left (KAN-994, ADR-311): fewer bytes before sign-in, but the first screen
// after it slower by as much (vite.config.ts, by DOOR).
//
// What still renames most files. A file name carries a hash of the file's
// content, and a file names the files it imports. So a change inside
// `shared`, `vendor` or `icons` renames every file that imports it, 120 or
// more of 186, much as before this change. They change like this:
//
//   vendor  when a dependency is updated, and also when any code, a lazily
//           loaded screen included, starts using a part of a start-up
//           dependency that nothing used before. Measured with one screen
//           using seven more exports of @tanstack/react-query: 139 of 187
//           files renamed (1,768 kB), against 89 of 243 (1,311 kB) before
//           this change. This case got worse.
//   shared  when its code is edited, and when a screen starts using an app
//           module that only the entry used so far: 120 of 186 files
//           (1,270 kB), against 216 of 241 (2,285 kB) before. This case got
//           better.
//   icons   when an icon joins or leaves the group: a screen starts using an
//           icon that only the shell showed so far (143 of 186 files,
//           1,299 kB, against 3 of 242 and 252 kB before; this case got
//           worse), or the shell starts showing an icon of a screen. An icon
//           that is new to the app renames two files on a screen and one in
//           the shell, as before.
//
// A changed text renames two files: its language's part and the entry, which
// alone names the language files (src/i18n/bundleLoaders.ts). Until
// KAN-992 it renamed 121 of 186 (1,539 kB for an English text, 1,570 kB for
// a German one): English was a start-up file, and the other three were named
// by `shared`.
//
// `react` changes with its package. The cure for all of it is to take the
// hashed names out of the files (an import map), which the bundler offers as
// an experimental option only: KAN-1020.
//
// chunk-groups.test.ts holds the declaration and builds the app to hold the
// result.
export const REACT = /node_modules[\\/](react|react-dom|scheduler)[\\/]/
export const ICONS = /node_modules[\\/]lucide-react[\\/]/
export const DEPENDENCY = /node_modules[\\/]/
/** Every dependency but the icons, which never go into `vendor`. */
export const VENDOR = /node_modules[\\/](?!lucide-react[\\/])/
/** The text bundles. No group takes them (see above); chunk-groups.test.ts
 * holds with this pattern that none of them is in a start-up file. */
export const LOCALE = /[\\/]src[\\/]i18n[\\/]locales[\\/]/

export const CHUNK_GROUPS: Rolldown.CodeSplittingGroup[] = [
  { name: 'react', test: REACT, priority: 4 },
  { name: 'icons', test: ICONS, tags: ['$initial'], minShareCount: 2, priority: 3 },
  { name: 'vendor', test: VENDOR, tags: ['$initial'], priority: 2 },
  { name: 'shared', tags: ['$initial'], minShareCount: 2, priority: 1 },
]
