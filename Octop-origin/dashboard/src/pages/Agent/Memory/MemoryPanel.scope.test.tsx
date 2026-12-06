import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { memoryDashboardApi } from "../../../api/modules/memoryDashboard";
import { statsCountsFixture } from "../../../test/memoryFixtures";
import MemoryPanel, { ACCOUNT_MEMORY_AGENT_ID } from "./MemoryPanel";

const world = vi.hoisted(() => ({
  agents: [] as Array<Record<string, unknown>>,
  user: null as Record<string, unknown> | null,
  mounts: [] as Array<[string, string | null]>,
}));

vi.mock("../../../context/AgentContext", () => ({
  useAgent: () => ({
    agents: world.agents,
    activeAgentId: "e1",
    setActiveAgent: vi.fn(),
  }),
}));
vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => world.user,
}));
vi.mock("../../../api/modules/memoryDashboard", () => ({
  memoryDashboardApi: { getScope: vi.fn(), statsCounts: vi.fn() },
}));

// Every pane is replaced by a probe that reports which store it was pointed at.
function Probe({ name, agentId }: { name: string; agentId: string | null }) {
  world.mounts.push([name, agentId]);
  return <div>{`${name}:${agentId}`}</div>;
}
vi.mock("./Overview", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="Overview" agentId={props.agentId} />
  ),
}));
vi.mock("./ProfileOverview", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="ProfileOverview" agentId={props.agentId} />
  ),
}));
vi.mock("./MemoryTree", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="MemoryTree" agentId={props.agentId} />
  ),
}));
vi.mock("./AtomsList", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="AtomsList" agentId={props.agentId} />
  ),
}));
vi.mock("./RawEventsList", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="RawEventsList" agentId={props.agentId} />
  ),
}));
vi.mock("./ConversationRecords", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="ConversationRecords" agentId={props.agentId} />
  ),
}));
vi.mock("./EpisodesList", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="EpisodesList" agentId={props.agentId} />
  ),
}));
vi.mock("./JournalList", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="JournalList" agentId={props.agentId} />
  ),
}));
vi.mock("./CandidatesReview", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="CandidatesReview" agentId={props.agentId} />
  ),
}));
vi.mock("./ProactiveConfig", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="ProactiveConfig" agentId={props.agentId} />
  ),
}));
vi.mock("./MemorySettings", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="MemorySettings" agentId={props.agentId} />
  ),
}));
vi.mock("./StrongMemory", () => ({
  default: (props: { agentId: string | null }) => (
    <Probe name="StrongMemory" agentId={props.agentId} />
  ),
}));

const api = vi.mocked(memoryDashboardApi);
const own = {
  agent_id: "e1",
  name: "My expert",
  kind: "expert",
  is_owner: true,
};
const shared = {
  agent_id: "s1",
  name: "Shared",
  kind: "expert",
  is_owner: false,
  is_shared: true,
};
const PICK_EXPERT = "请选择要查看或配置的专家";

beforeEach(() => {
  vi.clearAllMocks();
  world.agents = [];
  world.user = { id: 7, username: "alice", role: "user" };
  world.mounts = [];
  api.statsCounts.mockResolvedValue(
    statsCountsFixture({ candidates_pending: 0 }),
  );
});

describe("MemoryPanel in account scope", () => {
  it("opens for an account that owns no expert, reading the account's store", async () => {
    render(<MemoryPanel agentId={null} memoryScope="user" expertSelectable />);

    expect(
      await screen.findByText(`Overview:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(api.statsCounts).toHaveBeenCalledWith(ACCOUNT_MEMORY_AGENT_ID);
    // Memory settings configure an expert; there is none to configure.
    expect(screen.queryByRole("tab", { name: "设置" })).not.toBeInTheDocument();

    // Conversations belong to an expert, so that view is not offered.
    fireEvent.click(screen.getByRole("tab", { name: "记忆库" }));
    const conversations = screen.getByText("对话记录").closest("label");
    expect(conversations?.querySelector("input")?.disabled).toBe(true);
    expect(
      screen.getByText(`MemoryTree:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();

    // The emotional journal is account data; care settings are the expert's.
    fireEvent.click(screen.getByRole("tab", { name: "主动关心" }));
    expect(
      await screen.findByText(`EpisodesList:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(world.mounts.some(([name]) => name === "ProactiveConfig")).toBe(
      false,
    );
  });

  it("routes expert panes to the selected expert and tells the page", async () => {
    world.agents = [own];
    const onExpertPaneChange = vi.fn();
    render(
      <MemoryPanel
        agentId="e1"
        memoryScope="user"
        expertSelectable
        onExpertPaneChange={onExpertPaneChange}
      />,
    );
    expect(
      await screen.findByText(`Overview:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(onExpertPaneChange).toHaveBeenLastCalledWith(false);

    fireEvent.click(screen.getByRole("tab", { name: "设置" }));
    expect(await screen.findByText("MemorySettings:e1")).toBeInTheDocument();
    expect(onExpertPaneChange).toHaveBeenLastCalledWith(true);

    fireEvent.click(screen.getByRole("tab", { name: "手动档案" }));
    expect(
      await screen.findByText(`StrongMemory:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(onExpertPaneChange).toHaveBeenLastCalledWith(false);
  });

  it("offers no expert pane while the current expert is a shared one", async () => {
    world.agents = [shared];
    render(<MemoryPanel agentId="s1" memoryScope="user" />);

    expect(
      await screen.findByText(`Overview:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "设置" })).not.toBeInTheDocument();
  });

  it("asks for an expert to configure instead of using the shared one", async () => {
    world.agents = [shared, own];
    const onExpertPaneChange = vi.fn();
    render(
      <MemoryPanel
        agentId="s1"
        memoryScope="user"
        expertSelectable
        onExpertPaneChange={onExpertPaneChange}
      />,
    );
    expect(
      await screen.findByText(`Overview:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "设置" }));
    expect(await screen.findByText(PICK_EXPERT)).toBeInTheDocument();
    expect(world.mounts.some(([name]) => name === "MemorySettings")).toBe(
      false,
    );
    expect(onExpertPaneChange).toHaveBeenLastCalledWith(true);
  });

  it("fetches the scope itself when the caller does not know it", async () => {
    api.getScope.mockResolvedValue({ scope: "user" });
    render(<MemoryPanel agentId={null} />);

    expect(
      await screen.findByText(`Overview:${ACCOUNT_MEMORY_AGENT_ID}`),
    ).toBeInTheDocument();
    expect(api.getScope).toHaveBeenCalled();
  });
});

describe("MemoryPanel in agent scope", () => {
  it("keeps pointing every pane at the expert", async () => {
    render(<MemoryPanel agentId="e1" memoryScope="agent" />);

    expect(await screen.findByText("Overview:e1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "设置" }));
    expect(await screen.findByText("MemorySettings:e1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "手动档案" }));
    expect(await screen.findByText("StrongMemory:e1")).toBeInTheDocument();
  });

  it("still asks for an expert when none is selected", () => {
    render(<MemoryPanel agentId={null} memoryScope="agent" />);
    expect(screen.getByText("memory.noAgentSelected")).toBeInTheDocument();
    expect(api.statsCounts).not.toHaveBeenCalled();
  });
});
