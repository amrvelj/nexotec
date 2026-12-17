/**
 * KAN-1158 — the pixels a browser computes for a length DataGrid writes as
 * `var()` and `calc()`, which jsdom keeps as text: each `var(--x, fallback)`
 * takes the custom property from the element or its nearest ancestor that sets
 * it inline (the grid writes them on its table), else its fallback, and a
 * `calc()` of `+`-joined pixel lengths is summed. Anything else throws, so a
 * test never passes on a length it did not understand.
 */
export function resolvedLength(element: HTMLElement, property: "minWidth" | "left"): string {
  const value = element.style[property];
  if (!value) throw new Error(`no inline ${property} on the element`);
  return `${evaluate(element, value)}px`;
}

const INNERMOST_VAR = /var\((--[\w-]+)(?:,\s*([^()]*))?\)/;

function evaluate(element: HTMLElement, value: string): number {
  let text = value.trim();
  while (INNERMOST_VAR.test(text)) {
    text = text.replace(INNERMOST_VAR, (_match, name: string, fallback: string | undefined) => {
      const resolved = customProperty(element, name) ?? fallback?.trim();
      if (resolved === undefined) throw new Error(`${name} is not set and has no fallback`);
      return resolved;
    });
  }
  const sum = /^calc\((.*)\)$/.exec(text)?.[1] ?? text;
  return sum.split("+").reduce((total, term) => total + pixels(term.trim()), 0);
}

function customProperty(element: HTMLElement, name: string): string | undefined {
  for (let node: HTMLElement | null = element; node; node = node.parentElement) {
    const value = node.style.getPropertyValue(name);
    if (value) return value.trim();
  }
  return undefined;
}

function pixels(term: string): number {
  const match = /^(-?\d+(?:\.\d+)?)px$/.exec(term);
  if (!match) throw new Error(`not a pixel length: «${term}»`);
  return Number(match[1]);
}
