import ui from "./LibraryPage.module.less";
import { useEffect, useRef, useState } from "react";
import { Drawer, Input } from "antd";
import { Inbox, MessagesSquare, Search } from "lucide-react";
import cx from "classnames";
import { useTranslation } from "react-i18next";
import tabStyles from "../../../components/TabLabel/index.module.less";
import focusStyles from "./MemoryFocus.module.less";
import RelatedRecords from "./shared/RelatedRecords";
import CandidatesReview from "./CandidatesReview";
import ConversationRecords from "./ConversationRecords";
import EpisodesList from "./EpisodesList";
import JournalList from "./JournalList";
import MemoryTree from "./MemoryTree";
import ProactiveConfig from "./ProactiveConfig";
import MemorySettings from "./MemorySettings";
import MemoryFocus from "./MemoryFocus";
import Overview from "./Overview";
import RawEventsList from "./RawEventsList";
import StrongMemory from "./StrongMemory";
import styles from "./index.module.less";

import { Link, useLocation } from "react-router-dom";
import { memoryPaths, type MemoryArea } from "../../../routes/memoryPaths";

/**
 * Memory belongs to the signed-in account, never to an expert: the panels ask
 * for the account's store and the backend resolves it from the caller's
 * session. The sentinel id keeps the panels' existing shape — an id they can
 * pass around — without ever naming an expert.
 */
const ACCOUNT_MEMORY_ID = "current-user";

interface Props {
  area: MemoryArea;
  fill?: boolean;
  onNavigate: (area: MemoryArea, anchor?: string) => void;
}

export default function MemoryWorkspace({
  area,
  fill = true,
  onNavigate,
}: Props) {
  const { t } = useTranslation();
  const settingsStart = useRef<HTMLDivElement>(null);
  const previousArea = useRef(area);
  const care = useRef<HTMLElement>(null);
  const [panel, setPanel] = useState<"review" | "documents" | "topics" | null>(
    null,
  );
  const [revision, setRevision] = useState(0);
  const [conversationsView, setConversationsView] = useState<"records" | "raw">(
    "records",
  );
  const [conversationSearchText, setConversationSearchText] = useState("");
  const [conversationSearchTerm, setConversationSearchTerm] = useState("");
  const agentId = ACCOUNT_MEMORY_ID;
  const libraryActive = area === "library";
  const { search, hash } = useLocation();
  const navHash = ["#episodes", "#schedule", "#profile", "#list", "#all"].includes(
    hash,
  )
    ? ""
    : hash;
  useEffect(() => setPanel(null), [area]);

  useEffect(() => {
    const trimmed = conversationSearchText.trim();
    if (trimmed === conversationSearchTerm) return;
    const timer = window.setTimeout(() => {
      setConversationSearchTerm(trimmed);
    }, 180);
    return () => window.clearTimeout(timer);
  }, [conversationSearchText, conversationSearchTerm]);

  const inSettings = ["settings", "care", "episodes"].includes(area);
  const activeTab = inSettings ? "settings" : libraryActive ? "library" : area;

  useEffect(() => {
    const from = previousArea.current;
    previousArea.current = area;
    if (!inSettings) return;
    if (area === "settings" && from === "care") {
      settingsStart.current?.scrollIntoView?.({ block: "start" });
    }
    if (area === "care") {
      care.current?.focus({ preventScroll: true });
      care.current?.scrollIntoView?.({ block: "start" });
    }
  }, [area, hash, inSettings]);

  const settings = (
    <div ref={settingsStart} className={styles.settingsContent}>
      <MemorySettings agentId={agentId} memoryScope="user" />
      <section
        id="schedule"
        ref={care}
        tabIndex={-1}
        aria-label={t("memory.tabs.proactive")}
      >
        <ProactiveConfig
          agentId={agentId}
          onSwitchToEpisodes={() => onNavigate("episodes")}
        />
      </section>
    </div>
  );

  const links = [
    { to: "overview", label: t("memory.overview.dashboardTitle", "记忆概览") },
    { to: "library", label: t("memory.workspace.library", "记忆树") },
    {
      to: "conversations",
      label: t("memory.conversationHistory", "对话记录"),
    },
    { to: "settings", label: t("memory.tabs.settings", "设置") },
  ] as const;

  function activeContent() {
    if (inSettings) return settings;
    if (area === "overview") {
      return (
        <Overview
          key={agentId}
          agentId={agentId}
          memoryScope="user"
          onOpenSettings={() => onNavigate("settings")}
          onReviewCandidates={() => setPanel("review")}
          onViewConversations={() => onNavigate("conversations")}
        />
      );
    }
    if (area === "conversations") {
      const searchPlaceholder =
        conversationsView === "records"
          ? t("memory.conversationSearchPlaceholder", "搜索对话标题或会话 ID")
          : t("memory.raw.searchPlaceholder", "搜索素材内容");
      return (
        <section className={focusStyles.panel}>
          <header className={focusStyles.toolbar}>
            <Input
              className={focusStyles.search}
              type="search"
              prefix={<Search size={15} />}
              allowClear
              aria-label={searchPlaceholder}
              placeholder={searchPlaceholder}
              value={conversationSearchText}
              onChange={(e) => setConversationSearchText(e.target.value)}
            />
            <div className={focusStyles.views}>
              <div
                className={focusStyles.switcher}
                role="group"
                aria-label={t("memory.conversationHistory", "对话记录")}
              >
                <button
                  type="button"
                  aria-pressed={conversationsView === "records"}
                  onClick={() => setConversationsView("records")}
                >
                  <MessagesSquare size={14} aria-hidden />
                  {t("memory.conversationHistory", "对话记录")}
                </button>
                <button
                  type="button"
                  aria-pressed={conversationsView === "raw"}
                  onClick={() => setConversationsView("raw")}
                >
                  <Inbox size={14} aria-hidden />
                  {t("memory.library.viewRaw", "原始素材")}
                </button>
              </div>
            </div>
          </header>
          {conversationsView === "records" ? (
            <ConversationRecords agentId={agentId} />
          ) : (
            <RawEventsList agentId={agentId} />
          )}
        </section>
      );
    }
    return (
      <div className={ui.workspace}>
        <MemoryFocus
          key={hash === "#all" ? "all" : "tree"}
          startWithAll={hash === "#all"}
          agentId={agentId}
          revision={revision}
          view={hash === "#list" || hash === "#all" ? "list" : "atlas"}
          onViewChange={(next) =>
            onNavigate("library", next === "list" ? "#list" : "")
          }
          onManage={() => setPanel("review")}
        />
      </div>
    );
  }

  return (
    <div
      className={styles.memoryWorkspace}
      style={fill ? undefined : { height: "auto" }}
    >
      <div className={styles.memoryBar}>
        <nav
          className={cx(tabStyles.tabBarPlain, styles.memoryNav)}
          aria-label={t("personalization.tabs.memory")}
        >
          {links.map(({ to, label }) => (
            <Link
              key={to}
              to={{ pathname: memoryPaths[to], search, hash: navHash }}
              className={cx(
                tabStyles.tabPlain,
                to === activeTab && tabStyles.active,
              )}
              aria-current={to === activeTab ? "page" : undefined}
            >
              {label}
            </Link>
          ))}
        </nav>
      </div>
      <div
        key={activeTab}
        className={fill ? styles.memoryScroll : undefined}
      >
        {activeContent()}
      </div>
      <Drawer
        title={t("memory.tabs.candidates", "记忆沉淀")}
        open={panel === "review"}
        onClose={() => setPanel(null)}
        width="min(760px, 100vw)"
        rootClassName={ui.detailDrawer}
        destroyOnHidden
      >
        <CandidatesReview
          agentId={agentId}
          onReviewed={() => setRevision((n) => n + 1)}
        />
        <RelatedRecords label={t("memory.tabs.journal", "整理记录")}>
          <JournalList agentId={agentId} />
        </RelatedRecords>
      </Drawer>
      <Drawer
        title={t("memory.catalog.documents", "记忆文档")}
        open={panel === "documents"}
        onClose={() => setPanel(null)}
        width="min(720px, 100vw)"
        rootClassName={ui.detailDrawer}
        destroyOnHidden
      >
        <StrongMemory
          agentId={agentId}
          onReviewCandidates={() => setPanel("review")}
        />
      </Drawer>
      <Drawer
        title={t("memory.tabs.episodes", "情绪日记")}
        open={area === "episodes"}
        onClose={() => onNavigate("care")}
        width="min(640px, 100vw)"
        rootClassName={ui.detailDrawer}
        destroyOnHidden
      >
        <EpisodesList agentId={agentId} />
      </Drawer>
      <Drawer
        title={t("memory.tabs.library", "记忆树")}
        open={panel === "topics"}
        onClose={() => setPanel(null)}
        width="min(680px, 100vw)"
        rootClassName={ui.detailDrawer}
        destroyOnHidden
      >
        <MemoryTree agentId={agentId} />
      </Drawer>
    </div>
  );
}
