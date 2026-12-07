/*
 * Cross-expert rail search over owned AND shared experts.
 *
 * The rail search used to filter only the picked expert's session titles, so
 * searching an expert name (or a session living under another expert) always
 * came back empty. These tests pin the grouped result view: one group per
 * expert whose name or any session title matches — including shared experts
 * (which carry the 共享 tag, matching someone else's expert shared to me).
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../Experts/components/EditAgentDrawer", () => ({
  default: () => null,
}));
vi.mock("../../Experts/components/TeamDrawer", () => ({
  default: () => null,
}));
vi.mock("../../Experts/components/CreateFromExpertDrawer", () => ({
  default: () => null,
}));
vi.mock("../../Settings/AdvancedSettings/BridgeSettings", () => ({
  default: () => null,
}));

import { octopThreadsApi } from "../../../api/modules/octopThreads";
import type { OctopAgent } from "../../../context/AgentContext";
import MinimalAgentSessionNav from "./MinimalAgentSessionNav";

function agent(
  partial: Pick<OctopAgent, "id" | "agent_id" | "name"> &
    Partial<OctopAgent>,
): OctopAgent {
  return {
    description: null,
    persona_mbti: null,
    default_model: null,
    system_prompt: null,
    template_name: null,
    state: "running",
    last_error: null,
    icon: null,
    icon_name: null,
    icon_url: null,
    color: null,
    config: {},
    ...partial,
  };
}

/** My own expert plus someone else's expert shared to me. */
const agents = [
  agent({ id: 1, agent_id: "owned", name: "我的专家", user_id: 9 }),
  agent({
    id: 2,
    agent_id: "shared",
    name: "共享专家",
    user_id: 3,
    is_shared: true,
    is_owner: false,
  }),
];

describe("minimal expert nav cross-expert search", () => {
  beforeEach(() => {
    localStorage.clear();
    // The rail restores a picked expert; default the pick to my own expert.
    localStorage.setItem(
      "octop:chat:picked-agent-by-scope",
      JSON.stringify({ experts: "owned" }),
    );
    vi.spyOn(octopThreadsApi, "list").mockImplementation(async (id: string) =>
      id === "owned"
        ? [
            { thread_id: "owned-1", title: "owned 会话 1" },
            { thread_id: "owned-3", title: "owned 会话 3" },
          ]
        : [
            { thread_id: "shared-3", title: "shared 会话 3" },
            { thread_id: "shared-5", title: "shared 会话 5" },
          ],
    );
  });

  async function renderAndType(query: string) {
    render(
      <MemoryRouter>
        <MinimalAgentSessionNav
          agents={agents}
          activeId={null}
          activeAgentId={null}
          activeSessions={[]}
          onSelect={vi.fn()}
          onDeleteActive={vi.fn()}
          onRenameActive={vi.fn()}
          onPinActive={vi.fn()}
          onFork={vi.fn()}
        />
      </MemoryRouter>,
    );
    // Initial preview fetch, then start searching.
    await screen.findByText("owned 会话 1");
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: query },
    });
  }

  it("finds matching session titles under shared experts too", async () => {
    await renderAndType("会话 3");

    expect(await screen.findByText("owned 会话 3")).toBeTruthy();
    expect(screen.getByText("shared 会话 3")).toBeTruthy();
    // Non-matching titles stay hidden, from both experts.
    expect(screen.queryByText("owned 会话 1")).toBeNull();
    expect(screen.queryByText("shared 会话 5")).toBeNull();
  });

  it("shows all sessions of a shared expert whose name matches", async () => {
    await renderAndType("共享专家");

    expect(await screen.findByText("shared 会话 3")).toBeTruthy();
    expect(screen.getByText("shared 会话 5")).toBeTruthy();
    // The owned expert is not part of the result set.
    expect(screen.queryByText("owned 会话 1")).toBeNull();
  });

  it("shows the empty hint when nothing matches", async () => {
    await renderAndType("不存在的关键字");

    expect(await screen.findByText("没有匹配的会话")).toBeTruthy();
    expect(screen.queryByText("owned 会话 1")).toBeNull();
    expect(screen.queryByText("shared 会话 3")).toBeNull();
  });
});
