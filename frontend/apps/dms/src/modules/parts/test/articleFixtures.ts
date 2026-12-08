import type { PartsArticleLocationRead, PartsArticleRead, PartsArticleSummary } from '../../../api/types'

export const DEALERSHIP = 'dealership-1'
export const ARTICLES_PATH = new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles$`)
export const GRID_SCHEMA_PATH = new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles/grid-schema$`)
export const CHIP_COUNTS_PATH = new RegExp(`^/dealerships/${DEALERSHIP}/parts/articles/chip-counts$`)

export function summary(over: Partial<PartsArticleSummary> = {}): PartsArticleSummary {
  return {
    id: 'article-1',
    number: 'OL-5W30-LL',
    name: 'Motoröl 5W-30 Longlife',
    articleGroupName: 'Öle und Flüssigkeiten',
    kind: 'stock',
    unitName: 'l',
    manufacturer: null,
    manufacturerNumber: null,
    isActive: true,
    isUnchecked: false,
    inHouse: false,
    purchaseUnitName: 'Fass',
    purchaseUnitContent: '60.000',
    isListPriceOld: false,
    replacedByNumber: null,
    createdAt: '2026-12-01T08:00:00Z',
    updatedAt: '2026-12-01T08:00:00Z',
    ...over,
  }
}

export function location(over: Partial<PartsArticleLocationRead> = {}): PartsArticleLocationRead {
  return {
    locationId: 'location-1',
    locationName: 'Hauptsitz',
    shelf: {
      storagePlace: 'Öllager',
      minimum: '60.000',
      target: '200.000',
      preferredSupplierContactId: 'contact-9',
      preferredSupplierName: 'Beispiel Autoteile AG',
    },
    purchase: { price: { amount: '8.4250', entered: null, since: '2026-12-01T08:00:00Z', byName: 'Anna Chef' } },
    listPrice: { amount: '14.9000', entered: 'gross', since: '2026-12-01T08:00:00Z', byName: 'Anna Chef' },
    manualPrice: null,
    listPriceOld: false,
    salesPrice: { amount: '14.9000', source: 'list', entered: 'gross', since: '2026-12-01T08:00:00Z' },
    ...over,
  }
}

export function article(over: Partial<PartsArticleRead> = {}): PartsArticleRead {
  return {
    ...summary(),
    articleGroupId: 'group-1',
    unitId: 'unit-1',
    unitTakesDecimals: true,
    supplierNumbers: [{ supplierContactId: 'contact-9', supplierName: 'Beispiel Autoteile AG', number: 'BA-20100' }],
    locations: [location()],
    replacedBy: null,
    alternatives: [],
    mergedInto: null,
    version: 3,
    ...over,
  }
}
