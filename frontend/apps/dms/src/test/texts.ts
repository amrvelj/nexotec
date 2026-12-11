// KAN-438 — the app paints only once its start language's bundle is in
// (main.tsx waits for `i18nReady`; German is fetched on demand like French and
// Italian). Every test that reads texts starts from that same point: German
// loaded, every part of it (`needTexts()` with no list asks for all, so a test
// may render a screen without its `lazyPage`), English as the fallback. The app
// fetches English only when it is needed (KAN-992); the tests read English texts
// directly (`getFixedT('en')`) and expect a missing key to be known as missing at
// once, so here it is fetched up front.
// onDemandBundles.fallback.render.test.tsx starts i18n afresh without it.
//
// KAN-1114 — loading every German and English text costs about 0.6 s a file. A
// render test (jsdom) always pays it: `setup.ts` imports this module for every
// jsdom file. A node-environment test reads no texts unless it says so: one that
// does imports this module first (`import '<path>/test/texts'`), so it starts
// from the same point as a render test.
const { fetchTextsWith, loadFallbackTexts, needTexts } = await import('../i18n')
const { onDemandTexts } = await import('../i18n/bundleLoaders')
await fetchTextsWith(onDemandTexts)
await needTexts()
await loadFallbackTexts()

export {}
