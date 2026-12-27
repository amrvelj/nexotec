import type { ServicePackageRead } from '../../../../api/types'
import { entryName } from '../../../../shared/displayNames'

/** Case and accents do not decide a search: «räder», «Rader» and «RÄDER» are one word. */
const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/**
 * The packages whose name holds every typed word, in the user's language or as typed (KAN-1667,
 * criterion 13); nothing typed, nothing found. The packages of the «Schnellwahl» come first, in its
 * order, as the drawing shows them, then the others in the catalogue's order.
 */
export function findPackages(
  packages: readonly ServicePackageRead[],
  quickChoice: readonly string[],
  query: string,
  language: string,
): ServicePackageRead[] {
  const words = plain(query).split(/\s+/).filter(Boolean)
  if (words.length === 0) return []
  const holds = (name: string) => words.every((word) => plain(name).includes(word))
  const found = packages.filter((pkg) => holds(entryName(pkg, language)) || holds(pkg.name))
  const place = (pkg: ServicePackageRead) => {
    const index = quickChoice.indexOf(pkg.id)
    return index < 0 ? quickChoice.length : index
  }
  return [...found].sort((a, b) => place(a) - place(b))
}
