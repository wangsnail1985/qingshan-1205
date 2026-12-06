/**
 * Embeddable memory dashboard (tabs + content). Used by the Memory page,
 * Experts MemoryCatalogDrawer, and Personalization.
 *
 * Tab layout (simplified 2026-12-04, was 11 tabs):
 *   概览      Overview + lazy 整理流水 (JournalList)
 *   记忆库    Profile / Topic tree / Flat list / Raw events / Conversations
 *   记忆沉淀  Candidate review queue (pending badge)
 *   手动档案  Strong memory / User file (same component, different document)
 *   主动关心  Care settings / Emotional journal
 *   设置      Memory settings
 */

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Collapse, Empty, Segmented, Tabs, Typography } from "antd";
import type { LucideIcon } from "lucide-react";
import {
  Bell,
  Inbox,
  LayoutDashboard,
  Network,
  Pin,
  Settings,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import TabLabel from "../../../components/TabLabel";
import { useAgent } from "../../../context/AgentContext";
import { useCurrentUser } from "../../../hooks/useCurrentUser";
import { canManageExpert, isOwnedExpert } from "../../../utils/sharedExpert";

import ConversationRecords from "./ConversationRecords";
import Overview from "./Overview";
import ProfileOverview from "./ProfileOverview";
import AtomsList from "./AtomsList";
import RawEventsList from "./RawEventsList";
import EpisodesList from "./EpisodesList";
import JournalList from "./JournalList";
import CandidatesReview from "./CandidatesReview";
import MemoryTree from "./MemoryTree";
import ProactiveConfig from "./ProactiveConfig";
import MemorySettings from "./MemorySettings";
import StrongMemory from "./StrongMemory";

import {
  memoryDashboardApi,
  type MemoryScope,
} from "../../../api/modules/memoryDashboard";
import styles from "./index.module.less";

type MemoryTab =
  | "overview"
  | "library"
  | "candidates"
  | "documents"
  | "proactive"
  | "settings";

/** Memory library views: profile summary, topic tree, flat list, raw layer, chat history. */
type LibraryView = "profile" | "tree" | "atoms" | "raw" | "conversations";

/** Manual documents: the curated strong memory and the user profile file. */
type DocumentsView = "strong" | "user";

/** Proactive care: its settings and the emotional journal it draws on. */
type ProactiveView = "config" | "episodes";

interface TabDef {
  key: MemoryTab;
  labelKey: string;
  fallback: string;
  icon: LucideIcon;
  showPendingBadge?: boolean;
}

const TABS: TabDef[] = [
  {
    key: "overview",
    labelKey: "memory.tabs.overview",
    fallback: "概览",
    icon: LayoutDashboard,
  },
  {
    key: "library",
    labelKey: "memory.tabs.library",
    fallback: "记忆库",
    icon: Network,
  },
  {
    key: "candidates",
    labelKey: "memory.tabs.candidates",
    fallback: "记忆沉淀",
    showPendingBadge: true,
    icon: Inbox,
  },
  {
    key: "documents",
    labelKey: "memory.tabs.documents",
    fallback: "手动档案",
    icon: Pin,
  },
  {
    key: "proactive",
    labelKey: "memory.tabs.proactive",
    fallback: "主动关心",
    icon: Bell,
  },
  {
    key: "settings",
    labelKey: "memory.tabs.settings",
    fallback: "设置",
    icon: Settings,
  },
];

export interface MemoryPanelProps {
  agentId: string | null;
  /** Stretch tabs to fill parent height (desktop PageShell / drawer). */
  fill?: boolean;
  /** Who memory belongs to. Fetched from the server once when omitted. */
  memoryScope?: MemoryScope;
  /**
   * The surrounding page offers an expert picker, so a pane that needs an
   * expert may be opened before one is selected (the picker then supplies it).
   */
  expertSelectable?: boolean;
  /**
   * Reports whether the pane on show belongs to the selected expert — its
   * conversations, care settings or memory settings — rather than to the
   * account's store. Always ``false`` in agent scope.
   */
  onExpertPaneChange?: (expertScoped: boolean) => void;
}

/**
 * Agent id sent in account scope for everything that reads the account's
 * store. The server never looks it up: memory follows the signed-in account,
 * so the page works for an account that owns no expert at all.
 */
export const ACCOUNT_MEMORY_AGENT_ID = "current-user";

let scopeRequest: Promise<MemoryScope> | null = null;
function requestMemoryScope(): Promise<MemoryScope> {
  if (!scopeRequest) {
    scopeRequest = memoryDashboardApi
      .getScope()
      .then((res): MemoryScope => (res.scope === "user" ? "user" : "agent"))
      .catch(() => {
        // A failed lookup must not pin the scope for the rest of the session.
        scopeRequest = null;
        return "agent";
      });
  }
  return scopeRequest;
}

/** Memory tabs. Managed experts use the same pages; memory stays off until enabled. */
export function memoryTabsForKind(
  kind: string | null | undefined,
  {
    accountScope = false,
    expertSettings = true,
  }: { accountScope?: boolean; expertSettings?: boolean } = {},
): readonly TabDef[] {
  void kind;
  if (accountScope && !expertSettings) {
    // Memory settings configure one expert; an account without any has none
    // to configure, and its store is maintained on its own schedule.
    return TABS.filter((tab) => tab.key !== "settings");
  }
  return TABS;
}

export default function MemoryPanel({
  agentId,
  fill = true,
  memoryScope,
  expertSelectable = false,
  onExpertPaneChange,
}: MemoryPanelProps) {
  const { t } = useTranslation();
  const { agents } = useAgent();
  const user = useCurrentUser();
  const agentKind = agents.find((agent) => agent.agent_id === agentId)?.kind;

  const [fetchedScope, setFetchedScope] = useState<MemoryScope | null>(null);
  useEffect(() => {
    if (memoryScope !== undefined) return;
    let cancelled = false;
    void requestMemoryScope().then((scope) => {
      if (!cancelled) setFetchedScope(scope);
    });
    return () => {
      cancelled = true;
    };
  }, [memoryScope]);
  const scope: MemoryScope | null = memoryScope ?? fetchedScope;
  const accountScope = scope === "user";

  const [activeTab, setActiveTab] = useState<MemoryTab>("overview");
  const [libraryView, setLibraryView] = useState<LibraryView>("tree");
  const [documentsView, setDocumentsView] = useState<DocumentsView>("strong");
  const [proactiveView, setProactiveView] = useState<ProactiveView>("config");
  const [journalOpen, setJournalOpen] = useState(false);
  const [pendingCount, setPendingCount] = useState(0);
  const [expandEntityId, setExpandEntityId] = useState<string | undefined>(
    undefined,
  );
  const [expandKey, setExpandKey] = useState(0);

  // Conversations, care settings and memory settings belong to one expert.
  // In account scope they need an expert this account may configure; the
  // other panes read the account's store and need none.
  const activeAgent = agents.find((agent) => agent.agent_id === agentId);
  const expertConfigurable =
    Boolean(agentId) && canManageExpert(activeAgent ?? {}, user);
  const expertPanesAvailable =
    !accountScope ||
    expertConfigurable ||
    (expertSelectable && agents.some((agent) => isOwnedExpert(agent)));
  const expertId = accountScope && !expertConfigurable ? null : agentId;
  /** Reads the account's store in account scope; otherwise the expert's. */
  const storeAgentId = accountScope ? ACCOUNT_MEMORY_AGENT_ID : agentId;

  const tabs = useMemo(
    () =>
      memoryTabsForKind(agentKind, {
        accountScope,
        expertSettings: expertPanesAvailable,
      }),
    [accountScope, agentKind, expertPanesAvailable],
  );
  const visibleTab: MemoryTab = tabs.some((tab) => tab.key === activeTab)
    ? activeTab
    : tabs[0]?.key ?? "overview";
  // A pane chosen earlier can lose its expert (the scope changed, or the
  // current expert became a shared one); fall back to the account's own view.
  const shownLibraryView: LibraryView =
    !expertPanesAvailable && libraryView === "conversations"
      ? "tree"
      : libraryView;
  const shownProactiveView: ProactiveView =
    !expertPanesAvailable && proactiveView === "config"
      ? "episodes"
      : proactiveView;

  const expertScoped =
    accountScope &&
    (visibleTab === "settings" ||
      (visibleTab === "proactive" && shownProactiveView === "config") ||
      (visibleTab === "library" && shownLibraryView === "conversations"));
  useEffect(() => {
    onExpertPaneChange?.(expertScoped);
  }, [expertScoped, onExpertPaneChange]);

  useEffect(() => {
    if (!storeAgentId) {
      setPendingCount(0);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const c = await memoryDashboardApi.statsCounts(storeAgentId);
        if (!cancelled) setPendingCount(c.candidates_pending ?? 0);
      } catch {
        if (!cancelled) setPendingCount(0);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeAgentId, activeTab]);

  const tabItems = useMemo(() => {
    if (!storeAgentId) return [];

    const pickExpert = (
      <Empty
        description={t("memory.scope.pickExpert", "请选择要查看或配置的专家")}
        style={{ marginTop: 24 }}
      />
    );

    const libraryHintKey: Record<LibraryView, string> = {
      profile: "memory.library.hintProfile",
      tree: "memory.library.hintTree",
      atoms: "memory.library.hintAtoms",
      raw: "memory.library.hintRaw",
      conversations: accountScope
        ? "memory.library.hintConversationsExpert"
        : "memory.library.hintConversations",
    };
    const libraryHintFallback: Record<LibraryView, string> = {
      profile: "汇总专家对你的了解：偏好、关键主题与近期关注点",
      tree: "按人、项目、工具等主题，分组浏览相关记忆",
      atoms: "扁平展示全部记忆，可按重要程度筛选",
      raw: "提炼前捕获的原始对话记忆（条数与「对话记录」不一一对应）",
      conversations: accountScope
        ? "该专家与你的对话历史；记忆属于账号，由所有专家共享"
        : "记忆来源的完整对话历史",
    };

    const library = (
      <div>
        <div className={styles.librarySwitchRow}>
          <Segmented
            value={shownLibraryView}
            onChange={(v) => setLibraryView(v as LibraryView)}
            options={[
              {
                label: t("memory.library.viewProfile", "用户画像"),
                value: "profile",
              },
              {
                label: t("memory.library.viewTree", "主题视图"),
                value: "tree",
              },
              {
                label: t("memory.library.viewAtoms", "列表视图"),
                value: "atoms",
              },
              {
                label: t("memory.library.viewRaw", "原始素材"),
                value: "raw",
              },
              {
                label: t("memory.library.viewConversations", "对话记录"),
                value: "conversations",
                disabled: !expertPanesAvailable,
              },
            ]}
          />
          <span className={styles.librarySwitchHint}>
            {t(
              libraryHintKey[shownLibraryView],
              libraryHintFallback[shownLibraryView],
            )}
          </span>
        </div>
        {!expertPanesAvailable ? (
          <Typography.Text type="secondary">
            {t(
              "memory.scope.expertPanesNeedExpert",
              "对话记录、关心设置和记忆设置针对具体专家；账号级记忆的其他内容不依赖专家。",
            )}
          </Typography.Text>
        ) : null}
        {shownLibraryView === "profile" ? (
          <ProfileOverview
            agentId={storeAgentId}
            onReview={() => setActiveTab("candidates")}
            onViewAll={(entityId) => {
              setExpandEntityId(entityId);
              setExpandKey((k) => k + 1);
              setLibraryView("tree");
            }}
          />
        ) : shownLibraryView === "tree" ? (
          <MemoryTree
            key={expandKey}
            agentId={storeAgentId}
            initialExpandEntityId={expandEntityId}
          />
        ) : shownLibraryView === "atoms" ? (
          <AtomsList agentId={storeAgentId} />
        ) : shownLibraryView === "raw" ? (
          <RawEventsList agentId={storeAgentId} />
        ) : expertId ? (
          <ConversationRecords agentId={expertId} />
        ) : (
          pickExpert
        )}
      </div>
    );

    const documents = (
      <div>
        <div className={styles.librarySwitchRow}>
          <Segmented
            value={documentsView}
            onChange={(v) => setDocumentsView(v as DocumentsView)}
            options={[
              {
                label: t("memory.tabs.strong", "强记忆"),
                value: "strong",
              },
              {
                label: t("memory.tabs.userFile", "用户档案"),
                value: "user",
              },
            ]}
          />
          <span className={styles.librarySwitchHint}>
            {documentsView === "strong"
              ? t(
                  "memory.strong.hint",
                  "手工维护、始终生效的高优先级记忆，参与每轮对话",
                )
              : t("memory.userFile.hint", "你希望专家长期参考的个人档案信息")}
          </span>
        </div>
        {documentsView === "strong" ? (
          <StrongMemory
            key={storeAgentId}
            agentId={storeAgentId}
            onReviewCandidates={() => setActiveTab("candidates")}
          />
        ) : (
          <StrongMemory
            key={`${storeAgentId}:user`}
            agentId={storeAgentId}
            document="user"
            onReviewCandidates={() => setActiveTab("candidates")}
          />
        )}
      </div>
    );

    const proactive = (
      <div>
        <div className={styles.librarySwitchRow}>
          <Segmented
            value={shownProactiveView}
            onChange={(v) => setProactiveView(v as ProactiveView)}
            options={[
              {
                label: t("memory.proactive.viewConfig", "关心设置"),
                value: "config",
                disabled: !expertPanesAvailable,
              },
              {
                label: t("memory.tabs.episodes", "情绪日记"),
                value: "episodes",
              },
            ]}
          />
          <span className={styles.librarySwitchHint}>
            {shownProactiveView === "config"
              ? t(
                  "memory.proactive.hintConfig",
                  "设置专家在空闲时段主动关心的频率与范围",
                )
              : t(
                  "memory.proactive.hintEpisodes",
                  "主动关心参考的情绪与事件记录",
                )}
          </span>
        </div>
        {shownProactiveView === "config" ? (
          expertId ? (
            <ProactiveConfig
              agentId={expertId}
              onSwitchToEpisodes={() => setProactiveView("episodes")}
            />
          ) : (
            pickExpert
          )
        ) : (
          <EpisodesList agentId={storeAgentId} />
        )}
      </div>
    );

    const journalCollapse = (
      <Collapse
        className={styles.journalSection}
        activeKey={journalOpen ? ["journal"] : []}
        onChange={(keys) => {
          const list = Array.isArray(keys) ? keys : [keys];
          setJournalOpen(list.includes("journal"));
        }}
        items={[
          {
            key: "journal",
            label: t("memory.tabs.journal", "整理记录"),
            children: journalOpen ? (
              <JournalList agentId={storeAgentId} />
            ) : null,
          },
        ]}
      />
    );

    return tabs.map((tab) => {
      const showBadge = tab.showPendingBadge && pendingCount > 0;
      const label = (
        <TabLabel icon={tab.icon}>
          {t(tab.labelKey, tab.fallback)}
          {showBadge ? (
            <span className={styles.tabBadge}>{pendingCount}</span>
          ) : null}
        </TabLabel>
      );

      let children: ReactNode = null;
      switch (tab.key) {
        case "overview":
          children = (
            <Overview
              agentId={storeAgentId}
              memoryScope={scope ?? "agent"}
              extras={journalCollapse}
              onViewConversations={
                expertPanesAvailable
                  ? () => {
                      setLibraryView("conversations");
                      setActiveTab("library");
                    }
                  : undefined
              }
              onReviewCandidates={() => setActiveTab("candidates")}
              onOpenSettings={
                expertPanesAvailable
                  ? () => setActiveTab("settings")
                  : undefined
              }
            />
          );
          break;
        case "library":
          children = library;
          break;
        case "candidates":
          children = <CandidatesReview agentId={storeAgentId} />;
          break;
        case "documents":
          children = documents;
          break;
        case "proactive":
          children = proactive;
          break;
        case "settings":
          children = expertId ? (
            <MemorySettings agentId={expertId} memoryScope={scope ?? "agent"} />
          ) : (
            pickExpert
          );
          break;
      }

      return { key: tab.key, label, children };
    });
  }, [
    accountScope,
    documentsView,
    expandEntityId,
    expandKey,
    expertId,
    expertPanesAvailable,
    journalOpen,
    pendingCount,
    scope,
    shownLibraryView,
    shownProactiveView,
    storeAgentId,
    t,
    tabs,
  ]);

  // Scope not known yet (only when the caller left it to the panel).
  if (scope === null) return null;

  if (!storeAgentId) {
    return (
      <Empty
        description={t("memory.noAgentSelected")}
        style={{ marginTop: 64 }}
      />
    );
  }

  return (
    <Tabs
      className={styles.memoryTabs}
      style={fill ? undefined : { height: "auto" }}
      activeKey={visibleTab}
      onChange={(k) => setActiveTab(k as MemoryTab)}
      destroyOnHidden
      items={tabItems}
    />
  );
}
