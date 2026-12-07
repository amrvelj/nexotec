import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import { needTexts } from '../i18n'
import type { TextPart } from '../i18n/textParts'

// KAN-233: every screen but the sign-in is its own chunk, fetched when its
// route is first opened, so the first visit (and the first after every
// deploy) no longer downloads the whole application.

/** A screen's chunk could not be fetched — typically a tab opened before a
 * deploy asking for a hashed file the deploy replaced, or the network
 * dropping. Only this error gets the reload screen; any other error thrown
 * while rendering goes on to whatever handles it today. */
export class ChunkLoadError extends Error {
  constructor(cause: unknown) {
    // `cause` keeps the original error's type and stack for the console.
    super(cause instanceof Error ? cause.message : String(cause), { cause })
    this.name = 'ChunkLoadError'
  }
}

/** `React.lazy` for a module's named page export (a route screen takes no
 * props). A failed import rejects with `ChunkLoadError`; React's lazy caches
 * the rejection, which is right: the cure is a reload, never a silent retry.
 * Every rejection counts, not only a failed fetch: a chunk that throws while
 * it is evaluated (a top-level error) also shows the reload screen, which a
 * reload will not cure — it is logged with its cause. Browsers word a failed
 * fetch differently, so the message is not a reliable way to tell them apart.
 *
 * KAN-992 (ADR-293): the screen's texts are fetched beside its chunk, and the
 * screen paints once both are in, so it never shows a key or another language
 * first. `texts` names the parts of textParts.json the screen uses beyond
 * `core`; left out, the screen waits for every part, which is always right and
 * only slower. chunk-groups.test.ts fails when a screen that names its parts
 * uses one it does not name. Texts that cannot be fetched in the language or
 * in English show the reload screen too. */
export function lazyPage<K extends string, M extends Record<K, ComponentType<object>>>(
  load: () => Promise<M>,
  name: K,
  texts?: readonly Exclude<TextPart, 'core'>[],
): LazyExoticComponent<ComponentType<object>> {
  return lazy(() => loadScreen(load, name, texts))
}

/** What `lazyPage` hands to `React.lazy`: the screen's chunk and its texts,
 * side by side. Its own function for its test (lazyPage.texts.test.ts). */
export async function loadScreen<K extends string, M extends Record<K, ComponentType<object>>>(
  load: () => Promise<M>,
  name: K,
  texts?: readonly Exclude<TextPart, 'core'>[],
): Promise<{ default: M[K] }> {
  let module: M
  let textsIn: boolean
  try {
    ;[module, textsIn] = await Promise.all([load(), needTexts(texts)])
  } catch (err) {
    throw new ChunkLoadError(err)
  }
  if (!textsIn) throw new ChunkLoadError(new Error(`the texts of ${name} could not be fetched`))
  return { default: module[name] }
}
