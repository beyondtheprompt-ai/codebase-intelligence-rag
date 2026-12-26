/**
 * Citation marker parsing - the logic behind the citation thread.
 *
 * Kept out of Answer.tsx deliberately: this is pure logic with no JSX, it is the
 * product's signature behaviour, and a silent break here mislabels evidence. In
 * its own module it can be tested without a JSX transform.
 */

/** A `[Source N]` reference, including grouped forms like `[Source 4, 5]`. */
export const SOURCE_REF = /\[Source\s+(\d+(?:\s*(?:,|and)\s*\d+)*)\]/gi;

/** Inline spans Answer.tsx renders specially: bold, code, and source refs. */
export const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[Source\s+\d+(?:\s*(?:,|and)\s*\d+)*\])/gi;

/** Split the inside of a `[Source ...]` marker into its numbers. */
export function parseSourceIds(group: string): number[] {
  return group
    .split(/\s*(?:,|and)\s*/i)
    .map((part) => Number.parseInt(part, 10))
    .filter((value) => Number.isInteger(value));
}

/** Tokens for the deliberately small set of inline styles supported by Answer. */
export type InlineToken =
  | { kind: "text" | "code"; text: string }
  | { kind: "bold"; children: InlineToken[] }
  | { kind: "source"; ids: number[] };

/** Parse the contents of bold spans, but never interpret markers inside code. */
export function tokenizeInline(text: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  for (const piece of text.split(INLINE)) {
    if (!piece) continue;
    if (piece.startsWith("**") && piece.endsWith("**")) {
      tokens.push({ kind: "bold", children: tokenizeInline(piece.slice(2, -2)) });
    } else if (piece.startsWith("`") && piece.endsWith("`")) {
      tokens.push({ kind: "code", text: piece.slice(1, -1) });
    } else {
      const reference = /^\[Source\s+([\d\s,and]+)\]$/i.exec(piece);
      tokens.push(reference
        ? { kind: "source", ids: parseSourceIds(reference[1]) }
        : { kind: "text", text: piece });
    }
  }
  return tokens;
}

/**
 * Map each source id to its chip number, in order of first mention.
 *
 * The backend builds its citation list in order of first mention and drops ids
 * the model invented, so the Nth distinct source mentioned is the Nth chip. Ids
 * past `citationCount` get no chip: amber means "a real source backs this", so a
 * marker with nothing behind it must not wear it.
 */
export function buildChipNumbers(answer: string, citationCount: number): Map<number, number> {
  const order: number[] = [];
  for (const match of answer.matchAll(SOURCE_REF)) {
    for (const value of parseSourceIds(match[1])) {
      if (!order.includes(value)) order.push(value);
    }
  }

  const chips = new Map<number, number>();
  order.forEach((sourceId, position) => {
    if (position < citationCount) chips.set(sourceId, position + 1);
  });
  return chips;
}
