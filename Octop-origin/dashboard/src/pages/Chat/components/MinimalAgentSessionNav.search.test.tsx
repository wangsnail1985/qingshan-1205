/*
 * Cross-expert rail search over owned AND shared experts.
 *
 * The rail searches SESSION TITLES across every visible expert (owned and
 * shared), plus the CONVERSATION CONTENT of the picked expert's threads
 * (backend content-search, merged into the picked expert's group with a
 * snippet line). Results render grouped per expert below the expert picker,
 * which flips to 请选择专家 while results are up. Expert-name-only queries
 * match nothing: picking an expert is done through the picker, not search.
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
    vi.spyOn(octopThreadsApi, "contentSearch").mockResolvedValue([]);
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

  it("does not match expert names — sessions only", async () => {
    await renderAndType("共享专家");

    // 专家名不再参与匹配：搜索框只搜会话标题。
    expect(await screen.findByText("没有匹配的会话")).toBeTruthy();
    expect(screen.queryByText("shared 会话 3")).toBeNull();
    expect(screen.queryByText("shared 会话 5")).toBeNull();
  });

  it("flips the expert picker to 请选择专家 while results are up", async () => {
    await renderAndType("会话 3");

    // 结果显示期间，选择框不再显示已选专家，切为「请选择专家」。
    expect(await screen.findByText("shared 会话 3")).toBeTruthy();
    expect(screen.getByText("请选择专家")).toBeTruthy();
  });

  it("shows the empty hint when nothing matches", async () => {
    await renderAndType("不存在的关键字");

    expect(await screen.findByText("没有匹配的会话")).toBeTruthy();
    expect(screen.queryByText("owned 会话 1")).toBeNull();
    expect(screen.queryByText("shared 会话 3")).toBeNull();
  });

  it("includes content hits from the picked expert with a snippet line", async () => {
    const contentSearch = vi
      .spyOn(octopThreadsApi, "contentSearch")
      .mockImplementation(async (agentId: string, q: string) =>
        agentId === "owned" && q.includes("预算")
          ? [
              {
                thread_id: "owned-9",
                title: "nine",
                snippet: "…讨论了预算超支…",
              },
            ]
          : [],
      );

    await renderAndType("预算");

    // The title never matches; the row appears via the content hit.
    expect(await screen.findByText("nine")).toBeTruthy();
    expect(screen.getByText("…讨论了预算超支…")).toBeTruthy();
    // Content search is scoped to the picked expert only.
    expect(contentSearch).toHaveBeenCalledWith("owned", "预算");
    expect(screen.queryByText("shared 会话 3")).toBeNull();
  });

  it("does not duplicate a session whose title also matched", async () => {
    vi.spyOn(octopThreadsApi, "contentSearch").mockImplementation(
      async (agentId: string, q: string) =>
        agentId === "owned" && q.includes("会话 3")
          ? [{ thread_id: "owned-3", title: "owned 会话 3", snippet: "…正文…"
            }]
          : [],
    );

    await renderAndType("会话 3");

    // Wait for the debounced content response to land, then assert no dup.
    expect(await screen.findByText("…正文…")).toBeTruthy();
    expect(screen.getAllByText("owned 会话 3")).toHaveLength(1);
  });
});
