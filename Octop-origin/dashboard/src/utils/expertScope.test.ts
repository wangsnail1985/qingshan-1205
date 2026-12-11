import { describe, expect, it } from "vitest";
import {
  readRememberedExpertId,
  resolveExpertScopeId,
  writeRememberedExpertId,
} from "./expertScope";

const writer = { agent_id: "writer", is_owner: true, kind: "expert" };
const editor = { agent_id: "editor", is_owner: true, kind: "expert" };
const shared = { agent_id: "shared", is_owner: false, is_shared: true, kind: "expert" };
const crew = { agent_id: "crew", is_owner: true, kind: "team" };

describe("resolveExpertScopeId", () => {
  it("follows the global agent when it is a real expert", () => {
    expect(resolveExpertScopeId([writer, editor], "editor")).toBe("editor");
  });

  it("never resolves to a team", () => {
    expect(resolveExpertScopeId([writer, crew], "crew")).toBe("writer");
  });

  it("falls back to the remembered expert when the global agent is a team", () => {
    expect(resolveExpertScopeId([writer, editor, crew], "crew", "editor")).toBe(
      "editor",
    );
  });

  it("ignores a remembered expert that is a team or no longer exists", () => {
    expect(resolveExpertScopeId([writer, crew], "crew", "crew")).toBe("writer");
    expect(resolveExpertScopeId([writer], null, "gone")).toBe("writer");
  });

  it("falls back to the first expert the user can reach", () => {
    expect(resolveExpertScopeId([writer, shared], null)).toBe("writer");
    expect(resolveExpertScopeId([shared], null)).toBe("shared");
  });

  it("returns null when the account has no expert at all", () => {
    expect(resolveExpertScopeId([crew], "crew")).toBeNull();
    expect(resolveExpertScopeId([], null)).toBeNull();
  });
});

describe("remembered expert storage", () => {
  it("round-trips through localStorage", () => {
    writeRememberedExpertId("editor");
    expect(readRememberedExpertId()).toBe("editor");
    window.localStorage.clear();
    expect(readRememberedExpertId()).toBeNull();
  });
});
