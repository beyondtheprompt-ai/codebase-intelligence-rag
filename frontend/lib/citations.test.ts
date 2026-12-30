/**
 * Housekeeping H8 - the citation renumbering, tested.
 *
 * The failure this guards against is silent and specific: the backend builds its
 * citation list in order of first mention and drops ids the model invented, so
 * the Nth distinct source mentioned must be the Nth chip. If that mapping slips,
 * nothing crashes - the answer simply attributes a claim to the wrong file while
 * still wearing amber, the one colour that means "a real source backs this".
 * A wrong citation is worse than no citation.
 */

import { describe, expect, it } from "vitest";

import { buildChipNumbers, parseSourceIds, tokenizeInline } from "./citations";

describe("buildChipNumbers", () => {
  it("numbers sources in order of first mention, not by source id", () => {
    // The model cited 7 before 3; the chips must follow reading order.
    const chips = buildChipNumbers("Handled in [Source 7], then [Source 3].", 2);
    expect(chips.get(7)).toBe(1);
    expect(chips.get(3)).toBe(2);
  });

  it("gives a repeated source the same chip number both times", () => {
    const chips = buildChipNumbers("[Source 2] does it, and [Source 2] again.", 1);
    expect(chips.get(2)).toBe(1);
    expect(chips.size).toBe(1);
  });

  it("drops ids beyond the citation count so an invented source wears no amber", () => {
    const chips = buildChipNumbers("[Source 1], [Source 2], [Source 9].", 2);
    expect(chips.get(1)).toBe(1);
    expect(chips.get(2)).toBe(2);
    expect(chips.has(9)).toBe(false);
  });

  it("reads grouped citations, comma- or and-separated", () => {
    const chips = buildChipNumbers("Both [Source 4, 5] and [Source 6 and 7].", 4);
    expect([chips.get(4), chips.get(5), chips.get(6), chips.get(7)]).toEqual([1, 2, 3, 4]);
  });

  it("keeps grouped citations in order when AND is uppercase", () => {
    const chips = buildChipNumbers("[Source 4 AND 5] then [Source 1].", 3);
    expect([...chips]).toEqual([[4, 1], [5, 2], [1, 3]]);
  });

  it("is case-insensitive and tolerates extra whitespace", () => {
    expect(buildChipNumbers("see [source  8]", 1).get(8)).toBe(1);
  });

  it("returns nothing for an answer with no citations", () => {
    expect(buildChipNumbers("No evidence was found.", 0).size).toBe(0);
  });

  it("returns nothing when the backend resolved no citations", () => {
    // Every marker is unresolvable, so none may render as amber.
    expect(buildChipNumbers("Claimed in [Source 1].", 0).size).toBe(0);
  });
});

describe("parseSourceIds", () => {
  it("reads a single id", () => {
    expect(parseSourceIds("3")).toEqual([3]);
  });

  it("reads comma and 'and' separated groups", () => {
    expect(parseSourceIds("1, 2 and 3")).toEqual([1, 2, 3]);
  });

  it("keeps duplicates so the caller decides how to collapse them", () => {
    expect(parseSourceIds("2, 2")).toEqual([2, 2]);
  });
});

describe("tokenizeInline", () => {
  it("exposes citations inside bold spans in reading order", () => {
    expect(tokenizeInline("**Returns the record [Source 7]**. Then see [Source 3].")).toEqual([
      { kind: "bold", children: [
        { kind: "text", text: "Returns the record " },
        { kind: "source", ids: [7] },
      ] },
      { kind: "text", text: ". Then see " },
      { kind: "source", ids: [3] },
      { kind: "text", text: "." },
    ]);
  });

  it("preserves grouped and repeated source ids within bold", () => {
    expect(tokenizeInline("[Source 7] **Repeat [Source 7 and 9]**")).toEqual([
      { kind: "source", ids: [7] },
      { kind: "text", text: " " },
      { kind: "bold", children: [
        { kind: "text", text: "Repeat " },
        { kind: "source", ids: [7, 9] },
      ] },
    ]);
  });

  it("leaves inline code literal, including inside bold", () => {
    expect(tokenizeInline("`[Source 7]` **Use `[Source 3]`**")).toEqual([
      { kind: "code", text: "[Source 7]" },
      { kind: "text", text: " " },
      { kind: "bold", children: [
        { kind: "text", text: "Use " },
        { kind: "code", text: "[Source 3]" },
      ] },
    ]);
  });
});
