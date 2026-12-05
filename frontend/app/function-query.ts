export type FunctionMode = "definition" | "trace" | "impact";
export type WorkspaceIntent =
  | { kind: "empty" }
  | { kind: "question"; text: string }
  | { kind: "function"; mode: FunctionMode; symbol: string };

// Keep the accepted grammar narrow. Unknown sentences belong in repository Q&A;
// they are never silently reduced to the first code-looking word.
const name = "[A-Za-z_][A-Za-z0-9_]*(?:[.-][A-Za-z0-9_]+)*";
const symbol = "(?:`?)(" + name + ")(?:\\(\\))?(?:`?)";
const rules: Array<[FunctionMode, RegExp]> = [
  ["definition", new RegExp("^" + symbol + "$")],
  ["definition", new RegExp("^(?:where is|find|show(?: me)?|locate|go to)(?: the)?(?: definition of)?(?: function| method)? " + symbol + "(?: defined)?[?!.]?$", "i")],
  ["impact", new RegExp("^(?:what calls|who calls|(?:show(?: me)? )?callers of|(?:show(?: me)? )?impact of(?: changing)?)(?: the)?(?: function| method)? " + symbol + "[?!.]?$", "i")],
  ["trace", new RegExp("^(?:trace(?: the)?(?: calls? from)?|calls from|callees of)(?: the)?(?: function| method)? " + symbol + "[?!.]?$", "i")],
  ["trace", new RegExp("^what does " + symbol + " call[?!.]?$", "i")],
  ["trace", new RegExp("^(?:how does " + symbol + " work|what does " + symbol + " do)[?!.]?$", "i")],
];

export function interpretQuery(input: string): WorkspaceIntent {
  const text = input.trim();
  if (!text) return { kind: "empty" };
  for (const [mode, rule] of rules) {
    const match = rule.exec(text);
    const candidate = match?.slice(1).find(Boolean);
    if (candidate) return { kind: "function", mode, symbol: candidate };
  }
  return { kind: "question", text };
}

export function targetForMode(
  input: string,
  last: { input: string; id: string } | null,
): string | null {
  const text = input.trim();
  if (last?.input === text) return last.id;
  const intent = interpretQuery(text);
  return intent.kind === "function" ? intent.symbol : null;
}
