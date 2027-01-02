import type { Citation } from "@/lib/types";
import { formatCitation } from "@/lib/types";

/**
 * A source chip: the far end of the citation thread.
 *
 * The format is identical everywhere it appears — `path:start–end · symbol` —
 * so a citation read in an answer is recognisable in a list, a log, or the code
 * viewer that arrives in Phase 8. Amber marks evidence and nothing else.
 */
export function CitationChip({ citation, index }: { citation: Citation; index?: number }) {
  return (
    <li className="flex items-baseline gap-2 border border-hairline bg-white/55 px-2.5 py-1.5">
      {index === undefined ? null : (
        <span className="citation-marker not-italic" aria-hidden>
          {index}
        </span>
      )}
      <span className="min-w-0 flex-1 font-code text-xs leading-relaxed break-all">
        <span className="text-graphite">{formatCitation(citation)}</span>
        {citation.symbol ? (
          <span className="text-graphite/55"> · {citation.symbol}</span>
        ) : null}
      </span>
    </li>
  );
}

/**
 * The evidence list under an answer. Phase 8 makes these clickable and wires
 * them to a highlighted range in the dark code viewer.
 */
export function CitationList({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) {
    return (
      <p className="mt-4 border-l-2 border-hairline pl-3 font-code text-xs text-graphite/55">
        No sources — nothing in the index supported an answer.
      </p>
    );
  }

  const cited = citations.filter((citation) => citation.provenance !== "retrieved_context");
  const retrieved = citations.filter((citation) => citation.provenance === "retrieved_context");

  return (
    <>
      {cited.length > 0 && (
        <section className="mt-5">
          <h3 className="label text-graphite/45">Cited sources · {cited.length}</h3>
          <ul className="mt-2 grid gap-1.5">
            {cited.map((citation, position) => (
              <CitationChip
                key={`${citation.file}:${citation.start_line}-${position}`}
                citation={citation}
                index={position + 1}
              />
            ))}
          </ul>
        </section>
      )}
      {retrieved.length > 0 && (
        <section className="mt-5">
          <h3 className="label text-graphite/65">Retrieved context (not cited by the answer)</h3>
          <ul className="mt-2 grid gap-1.5">
            {retrieved.map((citation, position) => (
              <CitationChip
                key={`${citation.file}:${citation.start_line}-${position}`}
                citation={citation}
              />
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
