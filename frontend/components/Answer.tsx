import { Fragment, type ReactNode } from "react";

import { buildChipNumbers, tokenizeInline, type InlineToken } from "@/lib/citations";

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

function renderInline(tokens: InlineToken[], chips: Map<number, number>, keyPrefix: string): ReactNode[] {
  return tokens.map((token, index) => {
    const key = `${keyPrefix}-${index}`;
    if (token.kind === "bold") {
      return (
        <strong key={key} className="font-semibold">
          {renderInline(token.children, chips, key)}
        </strong>
      );
    }

    if (token.kind === "code") {
      return (
        <code
          key={key}
          className="rounded-sm bg-graphite/[0.055] px-1 py-0.5 font-code text-[0.85em]"
        >
          {token.text}
        </code>
      );
    }

    if (token.kind === "source") {
      const numbers = token.ids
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

    return <Fragment key={key}>{token.text}</Fragment>;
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
              {renderInline(tokenizeInline(line), chips, `${blockIndex}-${lineIndex}`)}
            </Fragment>
          ))}
        </p>
      ))}
    </div>
  );
}
