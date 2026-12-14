/**
 * SkillsTabs — the full three-tab skills surface (已安装 / 内置 / 技能市场):
 *   1. Customized Skills  (workspace kind, editable + deletable)
 *   2. Built-in Skills    (builtin kind, toggle only)
 *   3. Skill Market       (SkillHub marketplace)
 *
 * Extracted from the Skills page so it can be embedded both on the dedicated
 * `/skills` route and inside drawers (e.g. the expert skill catalog). It takes
 * an explicit `agentId` so callers decide which agent's skills to show.
 */

import { useMemo, useState } from "react";
import { Empty } from "antd";
import { Blocks, Sparkles, Store } from "lucide-react";
import { useTranslation } from "react-i18next";
import TabBar, {
  type TabBarItem,
} from "../../../../components/TabLabel/TabBar";
import InstalledSkillsTab from "./InstalledSkillsTab";
import SkillHubTab from "./SkillHubTab";
import { useSkills } from "../useSkills";
import { useUserSkills } from "../useUserSkills";
import styles from "../index.module.less";
import { useCurrentUser } from "../../../../hooks/useCurrentUser";
import { userCan } from "../../../../utils/permissions";

export type SkillsTab = "custom" | "builtin" | "skillhub";

const SKILL_TABS: TabBarItem<SkillsTab>[] = [
  { key: "custom", labelKey: "skills.customizedSkills", icon: Sparkles },
  { key: "builtin", labelKey: "skills.builtinSkills", icon: Blocks },
  { key: "skillhub", labelKey: "skills.tencentSkillHub", icon: Store },
];

/** Permission-filtered tab list, shared with the agent-bar nav on the skills page. */
export function buildSkillsTabs(
  currentUser: ReturnType<typeof useCurrentUser>,
): TabBarItem<SkillsTab>[] {
  return SKILL_TABS.filter((tab) => {
    if (tab.key === "custom") return userCan(currentUser, "skills");
    if (tab.key === "builtin") return userCan(currentUser, "skill_builtin");
    return userCan(currentUser, "skill_market");
  });
}

interface SkillsTabsProps {
  /** Agent whose skills are shown. */
  agentId: string | null;
  /**
   * Built-in tab's expert dropdown: when given, the caller owns the expert
   * scope (the personalization page keeps its own scope instead of following
   * the conversation's team). Omitted → the dropdown drives the global agent.
   */
  onExpertChange?: (agentId: string) => void;
  /**
   * Controlled mode: the nav (TabBar) is rendered externally in the agent
   * bar; pass the filtered list + selection and this component renders the
   * tab content only.
   */
  tabs?: TabBarItem<SkillsTab>[];
  activeTab?: SkillsTab;
  onTabChange?: (tab: SkillsTab) => void;
}

export default function SkillsTabs({
  agentId,
  onExpertChange,
  tabs: controlledTabs,
  activeTab: controlledTab,
  onTabChange,
}: SkillsTabsProps) {
  const { t } = useTranslation();
  const currentUser = useCurrentUser();
  const derivedTabs = useMemo(
    () => buildSkillsTabs(currentUser),
    [currentUser],
  );
  const tabs = controlledTabs ?? derivedTabs;
  const [uncontrolledTab, setUncontrolledTab] = useState<SkillsTab>("custom");
  const controlled = controlledTab !== undefined && onTabChange !== undefined;
  const activeTab = controlled ? controlledTab : uncontrolledTab;
  const resolvedTab = tabs.some((tab) => tab.key === activeTab)
    ? activeTab
    : tabs[0]?.key ?? "custom";
  const onInstalledTab = resolvedTab === "custom" || resolvedTab === "builtin";
  // 「我的技能」=用户级技能库：合并用户库全部技能，不随所选专家变化。
  const userSkills = useUserSkills(agentId, { enabled: onInstalledTab });
  // 「内置技能」按专家配置：走 /agents/{aid}/skills（启动时同步进工作区的
  // _builtin_skills + 按专家 skills_disabled 开关），工具栏里的专家下拉切换
  // 全局当前专家后由 agentId 依赖自动 refetch。
  const agentSkills = useSkills(agentId, {
    enabled: resolvedTab === "builtin",
  });
  // 「我的技能」页签另用一份静默的专家行：kind=workspace 的行来自用户库
  // 视图目录（挂载真相），只有这些库技能算「该专家的」——徽标据此显示，
  // 其余库技能不标「已启用」。静默失败（如远程专家打不通）只是不标徽标。
  const mountedSource = useSkills(agentId, {
    enabled: resolvedTab === "custom",
    quietErrors: true,
  });
  const installedSkills = resolvedTab === "builtin" ? agentSkills : userSkills;
  const mountedSkillSlugs = useMemo(() => {
    if (resolvedTab !== "custom") return null;
    return new Set(
      mountedSource.skills
        .filter((s) => s.kind === "workspace")
        .map((s) => s.slug),
    );
  }, [resolvedTab, mountedSource.skills]);

  const noAgent = (
    <Empty
      description={t("skills.noAgentSelected")}
      style={{ marginTop: 64 }}
    />
  );

  return (
    <div className={styles.skillsTabs}>
      {controlled ? null : (
        <TabBar
          tabs={tabs}
          activeKey={resolvedTab}
          onChange={(tab) => setUncontrolledTab(tab as SkillsTab)}
        />
      )}

      <div className={styles.skillsTabsContent}>
        {resolvedTab === "custom" || resolvedTab === "builtin" ? (
          agentId ? (
            <InstalledSkillsTab
              agentId={agentId}
              kind={resolvedTab === "builtin" ? "builtin" : "custom"}
              {...installedSkills}
              handlePublish={userSkills.handlePublish}
              mountedSkillSlugs={mountedSkillSlugs}
              onExpertChange={onExpertChange}
            />
          ) : (
            noAgent
          )
        ) : resolvedTab === "skillhub" && agentId ? (
          <SkillHubTab key={agentId} target={{ type: "agent", agentId }} />
        ) : (
          noAgent
        )}
      </div>
    </div>
  );
}
