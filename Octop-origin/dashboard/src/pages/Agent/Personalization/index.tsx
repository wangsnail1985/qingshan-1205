import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useTranslation } from "react-i18next";
import { Alert, Empty, Input } from "antd";
import {
  Bot,
  Download,
  Notebook,
  Plus,
  Puzzle,
  Search,
  Sparkles,
  Waypoints,
  Wrench,
} from "lucide-react";
import PageShell, { pageShellStyles } from "../../../layouts/PageShell";
import AgentSelector from "../../../components/AgentSelector";
import TabBar from "../../../components/TabLabel/TabBar";
import { useAgent } from "../../../context/AgentContext";
import { useIsMobile } from "../../../hooks/useIsMobile";
import { usePathTabs } from "../../../hooks/usePathTabs";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { isAgentChatReady } from "../../../utils/agentError";
import {
  readRememberedExpertId,
  resolveExpertScopeId,
  writeRememberedExpertId,
} from "../../../utils/expertScope";
import {
  PERSONALIZATION_TAB_PERMISSIONS,
  userCanKey,
} from "../../../utils/permissions";
import { isTeamAgent } from "../../../utils/teamAgent";
import SkillsTabs, {
  buildSkillsTabs,
  type SkillsTab,
} from "../Skills/components/SkillsTabs";
import ToolsTabs, { TOOL_TABS, type ToolsTab } from "../Tools/ToolsTabs";
import SubagentManager from "../../Experts/components/SubagentManager";
import AgentPluginsPanel from "./components/AgentPluginsPanel";
import MemoryPanel from "../Memory/MemoryPanel";
import ChannelsPanel from "../Channels/ChannelsPanel";
import memoryDashboardApi, {
  type MemoryScope,
} from "../../../api/modules/memoryDashboard";
import styles from "./index.module.less";

export type PersonalizationTab =
  | "skills"
  | "subagents"
  | "tools"
  | "plugins"
  | "memory"
  | "channels";

const PERSONALIZATION_TABS = [
  "skills",
  "subagents",
  "tools",
  "plugins",
  "memory",
  "channels",
] as const satisfies readonly PersonalizationTab[];

const TAB_ICONS = {
  skills: Sparkles,
  subagents: Bot,
  tools: Wrench,
  plugins: Puzzle,
  memory: Notebook,
  channels: Waypoints,
} as const;

export default function PersonalizationPage() {
  const { t } = useTranslation();
  const isMobile = useIsMobile();
  const user = useCurrentUser();
  const { activeAgentId, agents, setActiveAgent } = useAgent();
  const activeAgent = agents.find((a) => a.agent_id === activeAgentId);
  const isAllowed = useCallback(
    (tab: PersonalizationTab) =>
      userCanKey(user, PERSONALIZATION_TAB_PERMISSIONS[tab]),
    [user],
  );
  const defaultTab =
    PERSONALIZATION_TABS.find((tab) => isAllowed(tab)) ?? "skills";

  const { activeTab, handleTabChange, isMounted } = usePathTabs({
    basePath: "/personalization",
    tabs: PERSONALIZATION_TABS,
    storageKey: "octop:personalization:tab",
    defaultTab,
    isAllowed,
  });

  const pathTabs = useMemo(
    () => ({
      value: activeTab,
      onChange: handleTabChange,
      options: PERSONALIZATION_TABS.filter((value) => isAllowed(value)).map(
        (value) => {
          const Icon = TAB_ICONS[value];
          return {
            value,
            label: t(`personalization.tabs.${value}`),
            icon: <Icon size={14} strokeWidth={2} />,
          };
        },
      ),
    }),
    [activeTab, handleTabChange, isAllowed, t],
  );

  // 路径页签已展示当前分区,标题固定为「个性化」
  const pageTitle = t("personalization.title");
  // 技能页的四个页签提升到专家栏右侧:页签状态与过滤列表在此统一持有。
  const [skillsTab, setSkillsTab] = useState<SkillsTab>("custom");
  const skillTabs = useMemo(() => buildSkillsTabs(user), [user]);
  const resolvedSkillsTab: SkillsTab = skillTabs.some(
    (tab) => tab.key === skillsTab,
  )
    ? skillsTab
    : skillTabs[0]?.key ?? "custom";
  // 工具页两个页签同样提升到专家栏;子智能体的搜索/新增工具栏亦然。
  const [toolsTab, setToolsTab] = useState<ToolsTab>("builtin");
  const [subagentSearch, setSubagentSearch] = useState("");
  const [subagentCreateId, setSubagentCreateId] = useState(0);

  // 实例级记忆作用域:user = 记忆跟随账号，与专家无关;null = 尚未取到。
  const [memoryScope, setMemoryScope] = useState<MemoryScope | null>(null);
  useEffect(() => {
    let cancelled = false;
    memoryDashboardApi
      .getScope()
      .then((res) => {
        if (!cancelled) setMemoryScope(res.scope);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  // 账号级记忆下,只有属于所选专家的页签(对话记录/关心设置/记忆设置)才需要选专家。
  const [memoryExpertPane, setMemoryExpertPane] = useState(false);
  const onMemoryExpertPane = useCallback((expertScoped: boolean) => {
    setMemoryExpertPane(expertScoped);
  }, []);

  const showTeams = activeTab === "memory" || activeTab === "channels";
  // 团队是对话的宿主，不是可配置对象：技能/工具/插件/子智能体都挂在专家名下。
  // 全局当前 Agent 被对话里的团队占用时，本页仍解析出一个可用专家，
  // 不再显示「当前是团队…请选择专家」把用户卡死。
  const [rememberedExpertId, setRememberedExpertId] = useState<string | null>(
    () => readRememberedExpertId(),
  );
  const globalExpertId =
    activeAgent && !isTeamAgent(activeAgent) ? activeAgent.agent_id : null;
  // 全局当前 Agent 是专家时顺手记住它：之后在对话里选了团队再回来，
  // 本页仍停在这个专家上，而不是跳到别的专家。
  useEffect(() => {
    if (!globalExpertId) return;
    setRememberedExpertId(globalExpertId);
    writeRememberedExpertId(globalExpertId);
  }, [globalExpertId]);
  const scopedExpertId = useMemo(
    () => resolveExpertScopeId(agents, globalExpertId, rememberedExpertId),
    [agents, globalExpertId, rememberedExpertId],
  );
  // 团队页签（记忆/通道）仍以团队为作用域，其余页签一律按专家。
  const scopeAgentId = showTeams ? activeAgentId : scopedExpertId;
  const scopeAgent = agents.find((a) => a.agent_id === scopeAgentId) ?? null;

  // 切换专家时清空子智能体搜索(与 SubagentManager 原有重置行为一致)
  useEffect(() => {
    setSubagentSearch("");
  }, [scopeAgentId]);

  // 在本页选定专家：记住它，这样之后去对话选了团队再回来，本页仍停在这个专家。
  const handleSelectExpert = useCallback(
    (agentId: string) => {
      setActiveAgent(agentId);
      const picked = agents.find((a) => a.agent_id === agentId);
      if (picked && !isTeamAgent(picked)) {
        setRememberedExpertId(agentId);
        writeRememberedExpertId(agentId);
      }
    },
    [agents, setActiveAgent],
  );

  const managedAgent = scopeAgent?.kind === "managed";
  // 只有连一个专家都取不到时才拦（账号里没有任何专家可用）。
  const expertOnlyBlocked = !showTeams && !scopedExpertId;
  const expertRequired = t("agentSelector.expertsRequired", "此页需要专家");
  const expertOnly = (node: ReactNode) =>
    expertOnlyBlocked ? (
      <Empty style={{ marginTop: 24 }} description={expertRequired} />
    ) : (
      node
    );
  const subagentCreateDisabled =
    !scopeAgentId ||
    !isAgentChatReady(scopeAgent?.state ?? "stopped");

  return (
    <PageShell
      title={pageTitle}
      subtitle={t("personalization.description")}
      agentScoped
      agentBarContent={
        activeTab === "skills" ? (
          /* 技能四个页签均为用户/实例级，与所选专家无关：不放专家选择器 */
          <div className={styles.agentBarRow}>
            {skillTabs.length > 0 ? (
              <TabBar
                tabs={skillTabs}
                activeKey={resolvedSkillsTab}
                onChange={setSkillsTab}
              />
            ) : null}
            {activeAgentId ? (
              <>
                <button
                  type="button"
                  className={styles.skillActionBtn}
                  disabled={resolvedSkillsTab !== "custom"}
                  onClick={() =>
                    window.dispatchEvent(
                      new CustomEvent("octop:skills-installed-action", {
                        detail: "import",
                      }),
                    )
                  }
                >
                  <Download size={14} />
                  {t("skills.importSkills")}
                </button>
                <button
                  type="button"
                  className={styles.skillActionBtnPrimary}
                  disabled={resolvedSkillsTab !== "custom"}
                  onClick={() =>
                    window.dispatchEvent(
                      new CustomEvent("octop:skills-installed-action", {
                        detail: "create",
                      }),
                    )
                  }
                >
                  <Plus size={14} />
                  {t("skills.createSkill")}
                </button>
              </>
            ) : null}
          </div>
        ) : activeTab === "tools" ? (
          /* 工具页:两个页签提升到专家栏,与技能页布局对齐 */
          <div className={styles.agentBarRow}>
            <AgentSelector
              variant="dropdown"
              showLabel={false}
              showTeams={showTeams}
              value={scopeAgentId}
              onChange={handleSelectExpert}
            />
            <TabBar
              tabs={TOOL_TABS}
              activeKey={toolsTab}
              onChange={setToolsTab}
            />
          </div>
        ) : activeTab === "subagents" ? (
          /* 子智能体页:搜索框与新增按钮提升到专家栏 */
          <div className={styles.agentBarRow}>
            <AgentSelector
              variant="dropdown"
              showLabel={false}
              showTeams={showTeams}
              value={scopeAgentId}
              onChange={handleSelectExpert}
            />
            <Input
              allowClear
              prefix={<Search size={14} />}
              placeholder={t("subagents.searchPlaceholder")}
              value={subagentSearch}
              onChange={(e) => setSubagentSearch(e.target.value)}
              className={styles.agentBarSearch}
            />
            <button
              type="button"
              className={styles.skillActionBtnPrimary}
              style={{ marginLeft: "auto" }}
              disabled={subagentCreateDisabled}
              onClick={() => setSubagentCreateId((id) => id + 1)}
            >
              <Plus size={14} />
              {t("subagents.createSubagent")}
            </button>
          </div>
        ) : activeTab === "plugins" ? (
          /* 插件按专家配置：作用域与本页一致，不受对话里选中的团队影响 */
          <AgentSelector
            variant="dropdown"
            showLabel={false}
            showTeams={showTeams}
            value={scopeAgentId}
            onChange={handleSelectExpert}
          />
        ) : activeTab === "memory" &&
          (memoryScope === null ||
            (memoryScope === "user" && !memoryExpertPane)) ? /* 账号级记忆:记忆跟随用户；作用域未知或当前页签与专家无关时，专家栏留空。必须用空片段而非 null——PageShell 用 `??` 回退默认选择器，null 会被当成"未提供" */
        (
          <></>
        ) : (
          /* 通道页签以团队为作用域：沿用全局当前 Agent */
          <AgentSelector variant="dropdown" showLabel={false} showTeams />
        )
      }
      showTeams={showTeams}
      fill={!isMobile}
      pathTabs={pathTabs}
    >
      {scopeAgent?.bridge ? (
        <Alert
          type="info"
          showIcon
          message={t("chat.remoteExpert.editBanner")}
          description={
            activeTab === "tools"
              ? t("chat.remoteExpert.editTools")
              : activeTab === "plugins"
              ? t("chat.remoteExpert.editPlugins")
              : activeTab === "channels"
              ? t("chat.remoteExpert.editChannels")
              : undefined
          }
          style={{ marginBottom: 12 }}
        />
      ) : null}
      <div className={styles.panels}>
        {isMounted("skills") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "skills" ? "flex" : "none" }}
            aria-hidden={activeTab !== "skills"}
          >
            {expertOnly(
              <div className={pageShellStyles.fillChild}>
                <SkillsTabs
                  agentId={scopeAgentId}
                  onExpertChange={handleSelectExpert}
                  tabs={skillTabs}
                  activeTab={resolvedSkillsTab}
                  onTabChange={setSkillsTab}
                />
              </div>,
            )}
          </div>
        )}

        {isMounted("tools") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "tools" ? "flex" : "none" }}
            aria-hidden={activeTab !== "tools"}
          >
            {expertOnly(
              <div className={pageShellStyles.fillChild}>
                <ToolsTabs
                  agentId={scopeAgentId}
                  managed={managedAgent}
                  activeTab={toolsTab}
                  onTabChange={setToolsTab}
                />
              </div>,
            )}
          </div>
        )}

        {isMounted("plugins") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "plugins" ? "flex" : "none" }}
            aria-hidden={activeTab !== "plugins"}
          >
            {expertOnly(
              <div className={pageShellStyles.fillChild}>
                <AgentPluginsPanel agentId={scopeAgentId} />
              </div>,
            )}
          </div>
        )}

        {isMounted("subagents") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "subagents" ? "flex" : "none" }}
            aria-hidden={activeTab !== "subagents"}
          >
            {!scopeAgentId || expertOnlyBlocked ? (
              <Empty
                style={{ marginTop: isMobile ? 48 : 24 }}
                description={
                  expertOnlyBlocked ? expertRequired : t("subagents.pickAgent")
                }
              />
            ) : (
              <SubagentManager
                key={scopeAgentId}
                agentId={scopeAgentId}
                agentState={scopeAgent?.state ?? "stopped"}
                fillHeight={isMobile}
                hideToolbar
                search={subagentSearch}
                createRequestId={subagentCreateId}
              />
            )}
          </div>
        )}

        {isMounted("memory") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "memory" ? "flex" : "none" }}
            aria-hidden={activeTab !== "memory"}
          >
            {isMobile ? (
              <MemoryPanel
                agentId={activeAgentId}
                memoryScope={memoryScope ?? undefined}
                expertSelectable
                onExpertPaneChange={onMemoryExpertPane}
                fill={false}
              />
            ) : (
              <div className={pageShellStyles.fillChild}>
                <MemoryPanel
                  agentId={activeAgentId}
                  memoryScope={memoryScope ?? undefined}
                  expertSelectable
                  onExpertPaneChange={onMemoryExpertPane}
                  fill
                />
              </div>
            )}
          </div>
        )}

        {isMounted("channels") && (
          <div
            className={styles.panel}
            style={{ display: activeTab === "channels" ? "flex" : "none" }}
            aria-hidden={activeTab !== "channels"}
          >
            <div className={pageShellStyles.fillChild}>
              <ChannelsPanel agentId={activeAgentId} />
            </div>
          </div>
        )}
      </div>
    </PageShell>
  );
}
