import { Fragment, type ReactNode } from "react";

/**
 * Renders answer prose and turns `[Source N]` into the amber superscript
 * markers that begin the citation thread.
 *
 * Marker numbers are renumbered to match the source chips below. The backend
 * builds its citation list in order of first mention and drops ids the model
 * invented, so the Nth distinct source mentioned is the Nth chip. A marker with
 * no surviving chip behind it is removed rather than shown: amber means "a real
 * source backs this", so an unresolvable marker must not wear it.
 *
 * The inline markdown handled here is deliberately minimal — bold and code
 * spans, which local models emit constantly. Full rendering is a Phase 8
 * concern; leaving raw asterisks on screen just looks broken.
 */

const SOURCE_REF = /\[Source\s+(\d+(?:\s*(?:,|and)\s*\d+)*)\]/gi;
const INLINE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[Source\s+\d+(?:\s*(?:,|and)\s*\d+)*\])/gi;

/** Map each source id to its chip number, in order of first mention. */
function buildChipNumbers(answer: string, citationCount: number): Map<number, number> {
  const order: number[] = [];
  for (const match of answer.matchAll(SOURCE_REF)) {
    for (const part of match[1].split(/\s*(?:,|and)\s*/)) {
      const value = Number.parseInt(part, 10);
      if (Number.isInteger(value) && !order.includes(value)) order.push(value);
    }
  }

  const chips = new Map<number, number>();
  order.forEach((sourceId, position) => {
    if (position < citationCount) chips.set(sourceId, position + 1);
  });
  return chips;
}

function renderInline(text: string, chips: Map<number, number>, keyPrefix: string): ReactNode[] {
  return text.split(INLINE).map((piece, index) => {
    const key = `${keyPrefix}-${index}`;
    if (!piece) return null;

    if (piece.startsWith("**") && piece.endsWith("**")) {
      return (
        <strong key={key} className="font-semibold">
          {piece.slice(2, -2)}
        </strong>
      );
    }

    if (piece.startsWith("`") && piece.endsWith("`")) {
      return (
        <code
          key={key}
          className="rounded-sm bg-graphite/[0.055] px-1 py-0.5 font-code text-[0.85em]"
        >
          {piece.slice(1, -1)}
        </code>
      );
    }

    const reference = /^\[Source\s+([\d\s,and]+)\]$/i.exec(piece);
    if (reference) {
      const numbers = reference[1]
        .split(/\s*(?:,|and)\s*/)
        .map((part) => Number.parseInt(part, 10))
        .filter((value) => Number.isInteger(value))
        .map((value) => chips.get(value))
        .filter((value): value is number => value !== undefined);

      if (numbers.length === 0) return null; // invented source - show nothing
      return (
        <Fragment key={key}>
          {numbers.map((chipNumber, position) => (
            <sup key={chipNumber} className="citation-marker">
              {position > 0 ? "," : ""}
              {chipNumber}
            </sup>
          ))}
        </Fragment>
      );
    }

    return <Fragment key={key}>{piece}</Fragment>;
  });
}

export function Answer({ answer, citationCount }: { answer: string; citationCount: number }) {
  const chips = buildChipNumbers(answer, citationCount);
  const blocks = answer.split(/\n{2,}/).filter((block) => block.trim().length > 0);

  return (
    <div className="prose-answer">
      {blocks.map((block, blockIndex) => (
        <p key={blockIndex}>
          {block.split("\n").map((line, lineIndex) => (
            <Fragment key={lineIndex}>
              {lineIndex > 0 ? <br /> : null}
              {renderInline(line, chips, `${blockIndex}-${lineIndex}`)}
            </Fragment>
          ))}
        </p>
      ))}
    </div>
  );
}
