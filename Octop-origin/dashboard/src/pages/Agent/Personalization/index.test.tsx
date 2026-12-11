/**
 * Regression: 个性化各页签保持自己的专家作用域（2026-12-11 用户反馈）。
 *
 * 对话页会把所选 Agent（包括团队）写进全局当前 Agent 槽位；个性化里的
 * 技能/工具/插件/子智能体页签绝不能被团队接管——它们自行解析专家，
 * 不再显示「当前是团队…请选择专家」把用户卡死。作用域解析逻辑见
 * utils/expertScope.ts（本文件覆盖页面级整合行为）。
 */

import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PersonalizationPage from "./index";

const state = vi.hoisted(() => ({
  agents: [
    { agent_id: "writer", name: "写手", is_owner: true, kind: "expert" },
    { agent_id: "crew", name: "test100", is_owner: true, kind: "team" },
  ] as Array<{ agent_id: string; kind?: string }>,
  activeAgentId: "crew" as string | null,
  tab: "skills",
  setActiveAgent: vi.fn(),
  skillsProps: null as { agentId: string | null } | null,
  selectorProps: null as { value?: string | null; onChange?: (id: string) => void } | null,
}));

vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({
    activeAgentId: state.activeAgentId,
    agents: state.agents,
    setActiveAgent: state.setActiveAgent,
  }),
}));

vi.mock("../../../hooks/useCurrentUser", () => ({
  // admin 角色在 userCan 里直接放行，省去逐项权限桩。
  useCurrentUser: () => ({ role: "admin" }),
}));

vi.mock("../../../hooks/useIsMobile", () => ({
  useIsMobile: () => false,
}));

vi.mock("../../../hooks/usePathTabs", () => ({
  usePathTabs: () => ({
    activeTab: state.tab,
    pathTab: state.tab,
    isBare: false,
    handleTabChange: vi.fn(),
    // 只挂载当前页签，避免断言被其它面板干扰。
    isMounted: (tab: string) => tab === state.tab,
    isTab: (value: string | null | undefined): value is string =>
      typeof value === "string" && value === state.tab,
  }),
}));

vi.mock("../../../layouts/PageShell", () => ({
  default: ({
    agentBarContent,
    children,
  }: {
    agentBarContent?: React.ReactNode;
    children?: React.ReactNode;
  }) => (
    <div>
      <div data-testid="agent-bar">{agentBarContent}</div>
      {children}
    </div>
  ),
  pageShellStyles: { fillChild: "fill-child" },
}));

vi.mock("../../../components/AgentSelector", () => ({
  default: (
    props: { value?: string | null; onChange?: (id: string) => void },
  ) => {
    state.selectorProps = props;
    return (
      <button
        type="button"
        data-testid="agent-selector"
        data-value={props.value ?? ""}
        onClick={() => props.onChange?.("writer")}
      />
    );
  },
}));

vi.mock("../Skills/components/SkillsTabs", () => ({
  default: (props: { agentId: string | null }) => {
    state.skillsProps = props;
    return (
      <div data-testid="skills-tabs" data-agent-id={props.agentId ?? ""} />
    );
  },
  buildSkillsTabs: () => [
    { key: "custom", labelKey: "skills.customizedSkills", icon: () => null },
  ],
}));

vi.mock("../Tools/ToolsTabs", () => ({
  default: () => <div data-testid="tools-tabs" />,
  TOOL_TABS: [
    { key: "builtin", labelKey: "tools.builtinTools", icon: () => null },
  ],
}));

vi.mock("../../Experts/components/SubagentManager", () => ({
  default: () => <div data-testid="subagent-manager" />,
}));

vi.mock("./components/AgentPluginsPanel", () => ({
  default: () => <div data-testid="plugins-panel" />,
}));

vi.mock("../Memory/MemoryPanel", () => ({
  default: () => <div data-testid="memory-panel" />,
}));

vi.mock("../Channels/ChannelsPanel", () => ({
  default: () => <div data-testid="channels-panel" />,
}));

vi.mock("../../../api/modules/memoryDashboard", () => ({
  // 挂起不落定：记忆作用域与本页作用域回归无关，落定反而触发 act() 警告。
  default: { getScope: vi.fn(() => new Promise(() => {})) },
}));

describe("Personalization expert scope", () => {
  beforeEach(() => {
    window.localStorage.clear();
    state.agents = [
      { agent_id: "writer", name: "写手", is_owner: true, kind: "expert" },
      { agent_id: "crew", name: "test100", is_owner: true, kind: "team" },
    ];
    state.activeAgentId = "crew";
    state.tab = "skills";
    state.setActiveAgent.mockClear();
    state.skillsProps = null;
    state.selectorProps = null;
  });

  it("scopes skills to an expert even when the conversation picked a team", () => {
    render(<PersonalizationPage />);

    // 技能页签拿到的是解析出的专家，而不是对话里选的团队。
    expect(screen.getByTestId("skills-tabs")).toHaveAttribute(
      "data-agent-id",
      "writer",
    );
    // 既没有团队拦截文案，也没有「需要专家」空态。
    expect(screen.queryByText(/当前是团队/)).not.toBeInTheDocument();
    expect(screen.queryByText("此页需要专家")).not.toBeInTheDocument();
  });

  it("only blocks when the account has no expert at all", () => {
    state.agents = [{ agent_id: "crew", kind: "team" }];
    render(<PersonalizationPage />);

    expect(screen.queryByTestId("skills-tabs")).not.toBeInTheDocument();
    expect(screen.getByText("此页需要专家")).toBeInTheDocument();
  });

  it("keeps the tools tab scoped to the expert and remembers the pick", () => {
    state.tab = "tools";
    render(<PersonalizationPage />);

    // 工具页专家下拉的受控值同样是专家，不受全局团队影响。
    expect(state.selectorProps?.value).toBe("writer");
    expect(screen.getByTestId("agent-selector")).toHaveAttribute(
      "data-value",
      "writer",
    );

    // 在本页选定专家：写回全局槽位并记住，团队选择不影响这里。
    fireEvent.click(screen.getByTestId("agent-selector"));
    expect(state.setActiveAgent).toHaveBeenCalledWith("writer");
    expect(window.localStorage.getItem("octop:personalization:expert")).toBe(
      "writer",
    );
  });
});
