import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CitationList } from "./Citation";
import type { Citation } from "../lib/types";

const source: Citation = {
  file: "auth/service.py",
  start_line: 1,
  end_line: 4,
  symbol: null,
  commit_hash: "abc123",
};

describe("CitationList", () => {
  it("shows retrieved context without a citation badge", () => {
    const html = renderToStaticMarkup(
      <CitationList citations={[{ ...source, provenance: "retrieved_context" }]} />,
    );

    expect(html).toContain("Retrieved context (not cited by the answer)");
    expect(html).toContain("auth/service.py:1–4");
    expect(html).not.toContain("citation-marker");
    expect(html).not.toContain("Cited sources");
  });

  it("keeps actual citations numbered and labels them separately", () => {
    const html = renderToStaticMarkup(
      <CitationList citations={[{ ...source, provenance: "cited" }]} />,
    );

    expect(html).toContain("Cited sources");
    expect(html).toContain("citation-marker");
    expect(html).not.toContain("Retrieved context");
  });
});
