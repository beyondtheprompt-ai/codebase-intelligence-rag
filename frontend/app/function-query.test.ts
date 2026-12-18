import { describe, expect, it } from "vitest";
import { interpretQuery, targetForMode } from "./function-query";

describe("function finder", () => {
  it.each([
    ["read_scalar", "definition", "read_scalar"],
    ["requests.api.get()", "definition", "requests.api.get"],
    ["Where is the function read_scalar defined?", "definition", "read_scalar"],
    ["show me the definition of `read_scalar`", "definition", "read_scalar"],
    ["What calls read_scalar?", "impact", "read_scalar"],
    ["show me impact of changing requests.api.request", "impact", "requests.api.request"],
    ["What does requests.api.get() call?", "trace", "requests.api.get"],
    ["Trace calls from `bake()`", "trace", "bake"],
    ["How does requests.api.get work?", "trace", "requests.api.get"],
    ["What does read_scalar do?", "trace", "read_scalar"],
  ])("routes %s", (text, mode, symbol) => {
    expect(interpretQuery(text)).toEqual({ kind: "function", mode, symbol });
  });

  it("preserves broad and multi-symbol questions", () => {
    expect(interpretQuery("   ")).toEqual({ kind: "empty" });
    const text = "What calls get and post?";
    expect(interpretQuery(text)).toEqual({ kind: "question", text });
    const general = "How is a repository indexed?";
    expect(interpretQuery(general)).toEqual({ kind: "question", text: general });
  });

  it("uses a picked definition only when the submitted input has not changed", () => {
    const last = { input: "get", id: "requests/api.py:74" };
    expect(targetForMode("get ", last)).toBe(last.id);
    expect(targetForMode("request", last)).toBe("request");
    expect(targetForMode("Who calls request?", last)).toBe("request");
    expect(targetForMode("Where are the docs?", last)).toBeNull();
  });
});
