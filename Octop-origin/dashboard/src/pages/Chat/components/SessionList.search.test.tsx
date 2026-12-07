/*
 * Cross-expert search in the classic session list ("搜索专家或会话").
 *
 * Mirrors MinimalAgentSessionNav.search.test.tsx: the list searches every
 * in-scope expert (names and session titles), grouped per expert, instead of
 * only filtering the picked expert's session titles.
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
import SessionList from "./SessionList";

function agent(
  partial: Pick<OctopAgent, "id" | "agent_id" | "name">,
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

const agents = [
  agent({ id: 1, agent_id: "shared", name: "共享专家" }),
  agent({ id: 2, agent_id: "other", name: "其他专家" }),
];

describe("classic session list cross-expert search", () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem(
      "octop:chat:picked-agent-by-scope",
      JSON.stringify({ experts: "shared" }),
    );
    vi.spyOn(octopThreadsApi, "list").mockImplementation(async (id: string) =>
      id === "shared"
        ? [
            { thread_id: "shared-1", title: "shared 会话 1" },
            { thread_id: "shared-3", title: "shared 会话 3" },
          ]
        : [
            { thread_id: "other-3", title: "other 会话 3" },
            { thread_id: "other-5", title: "other 会话 5" },
          ],
    );
  });

  async function renderAndType(query: string) {
    render(
      <MemoryRouter>
        <SessionList
          agents={agents}
          sessions={[]}
          activeId={null}
          activeAgentId={null}
          onSelect={vi.fn()}
          onLoadMore={vi.fn()}
          onDelete={vi.fn()}
          onRename={vi.fn()}
          onPin={vi.fn()}
          onFork={vi.fn()}
        />
      </MemoryRouter>,
    );
    // The search box sits below the list; type once previews are in place.
    await screen.findByText("shared 会话 1");
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: query },
    });
  }

  it("finds matching session titles under every expert", async () => {
    await renderAndType("会话 3");

    expect(await screen.findByText("shared 会话 3")).toBeTruthy();
    expect(screen.getByText("other 会话 3")).toBeTruthy();
    expect(screen.queryByText("shared 会话 1")).toBeNull();
    expect(screen.queryByText("other 会话 5")).toBeNull();
  });

  it("does not match expert names — sessions only", async () => {
    await renderAndType("其他专家");

    // 专家名不参与匹配：搜索框只搜会话标题。
    expect(await screen.findByText("没有匹配的会话")).toBeTruthy();
    expect(screen.queryByText("other 会话 3")).toBeNull();
    expect(screen.queryByText("other 会话 5")).toBeNull();
  });

  it("flips the expert picker to 请选择专家 while results are up", async () => {
    await renderAndType("会话 3");

    // 结果显示期间，选择框不再显示已选部门专家，切为「请选择专家」。
    expect(await screen.findByText("other 会话 3")).toBeTruthy();
    expect(screen.getByText("请选择专家")).toBeTruthy();
  });

  it("shows the empty hint when nothing matches", async () => {
    await renderAndType("不存在的关键字");

    expect(await screen.findByText("没有匹配的会话")).toBeTruthy();
    expect(screen.queryByText("shared 会话 1")).toBeNull();
  });
});
