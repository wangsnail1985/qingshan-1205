/**
 * FloatingChat — compact agent chat docked at the bottom-right of Office.
 *
 * Layout (top → bottom):
 *   • expert selector + "返回工作区" button + collapse/expand button
 *   • collapsible conversation process area (the real Chat page message list;
 *     hidden by default)
 *   • the original chat composer (the real ChatInput from the Chat page)
 *
 * The composer and message list come from the same-origin `/chat/<agentId>?embed=1`
 * iframe so they share the exact UI and WebSocket/session state of the main chat
 * page (including the WordCraft document + selection context injection).
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router-dom";
import {
  Bot,
  ChevronDown,
  ChevronUp,
  FolderOpen,
} from "lucide-react";

import {
  selectEnabledExperts,
  useAgent,
} from "../../context/AgentContext";
import { useTheme } from "../../context/ThemeContext";
import { publicUrl } from "../../utils/publicUrl";

const EXPANDED_HEIGHT = "min(560px, calc(100vh - 160px))";

function clampCollapsedHeight(value: number): number {
  return Math.max(120, Math.min(340, Math.round(value)));
}

export default function FloatingChat({ agentId }: { agentId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { agents } = useAgent();
  const { mode, palette, customColor } = useTheme();

  const [selectedAgentId, setSelectedAgentId] = useState(agentId);
  const [collapsed, setCollapsed] = useState(true);
  const [collapsedHeight, setCollapsedHeight] = useState(190);
  const collapsedRef = useRef(collapsed);
  collapsedRef.current = collapsed;
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const composerObserverRef = useRef<ResizeObserver | null>(null);
  const setupTimerRef = useRef<number | null>(null);

  // The embedded ChatPage is a separate document and keeps its own theme
  // state. Tell it to re-read the (already updated) stored appearance
  // whenever the host theme changes or the iframe becomes ready, so the
  // composer never stays dark in light mode (or vice versa).
  const syncEmbeddedTheme = useCallback(() => {
    const win = iframeRef.current?.contentWindow;
    if (!win) return;
    try {
      win.postMessage({ type: "octop:appearance-sync" }, window.location.origin);
    } catch {
      /* iframe navigating */
    }
  }, []);

  useEffect(() => {
    syncEmbeddedTheme();
    const first = window.setTimeout(syncEmbeddedTheme, 150);
    const second = window.setTimeout(syncEmbeddedTheme, 600);
    return () => {
      window.clearTimeout(first);
      window.clearTimeout(second);
    };
  }, [mode, palette, customColor, selectedAgentId, syncEmbeddedTheme]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.source !== iframeRef.current?.contentWindow) return;
      const data = event.data as { type?: unknown } | null;
      if (data?.type === "octop:embed-ready") syncEmbeddedTheme();
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [syncEmbeddedTheme]);

  useEffect(() => {
    setSelectedAgentId(agentId);
  }, [agentId]);

  const agentOptions = useMemo(() => {
    const enabled = selectEnabledExperts(agents, selectedAgentId, {
      pinActive: true,
    });
    if (enabled.some((item) => item.agent_id === selectedAgentId)) {
      return enabled;
    }
    const current = agents.find(
      (item) => item.agent_id === selectedAgentId,
    );
    return current ? [current, ...enabled] : enabled;
  }, [agents, selectedAgentId]);

  useEffect(() => {
    if (
      agentOptions.length > 0 &&
      !agentOptions.some((item) => item.agent_id === selectedAgentId)
    ) {
      setSelectedAgentId(agentOptions[0].agent_id);
    }
  }, [agentOptions, selectedAgentId]);

  const selectedAgentName =
    agentOptions.find((item) => item.agent_id === selectedAgentId)?.name ||
    agents.find((item) => item.agent_id === selectedAgentId)?.name ||
    selectedAgentId;

  const measureComposer = useCallback((doc: Document): number | null => {
    const composer = doc.querySelector<HTMLElement>('[class*="chatInput"]');
    if (!composer) return null;
    const height = composer.getBoundingClientRect().height;
    if (!Number.isFinite(height) || height <= 0) return null;
    return clampCollapsedHeight(height);
  }, []);

  const applyEmbedState = useCallback(
    (isCollapsed: boolean) => {
      const iframe = iframeRef.current;
      const doc = iframe?.contentDocument;
      if (!iframe || !doc) return;
      doc.documentElement.setAttribute(
        "data-office-embed-collapsed",
        isCollapsed ? "1" : "0",
      );
      if (!isCollapsed) return;
      const measure = () => {
        const measured = measureComposer(doc);
        if (measured != null) setCollapsedHeight(measured);
      };
      measure();
      window.setTimeout(measure, 120);
      window.setTimeout(measure, 400);
    },
    [measureComposer],
  );

  const observeComposer = useCallback(
    (doc: Document) => {
      composerObserverRef.current?.disconnect();
      composerObserverRef.current = null;
      const composer = doc.querySelector<HTMLElement>('[class*="chatInput"]');
      if (!composer || typeof ResizeObserver === "undefined") return;
      const observer = new ResizeObserver(() => {
        const measured = measureComposer(doc);
        if (measured != null) setCollapsedHeight(measured);
      });
      observer.observe(composer);
      composerObserverRef.current = observer;
    },
    [measureComposer],
  );

  useEffect(() => {
    return () => {
      if (setupTimerRef.current != null) {
        window.clearTimeout(setupTimerRef.current);
        setupTimerRef.current = null;
      }
      composerObserverRef.current?.disconnect();
      composerObserverRef.current = null;
    };
  }, []);

  useEffect(() => {
    applyEmbedState(collapsed);
  }, [applyEmbedState, collapsed]);

  const handleIframeLoad = useCallback(() => {
    if (setupTimerRef.current != null) {
      window.clearTimeout(setupTimerRef.current);
      setupTimerRef.current = null;
    }
    syncEmbeddedTheme();
    window.setTimeout(syncEmbeddedTheme, 250);
    window.setTimeout(syncEmbeddedTheme, 900);
    let attempts = 0;
    const setup = () => {
      setupTimerRef.current = null;
      const iframe = iframeRef.current;
      const doc = iframe?.contentDocument;
      if (!iframe || !doc) return;
      applyEmbedState(collapsedRef.current);
      if (doc.querySelector('[class*="chatInput"]')) {
        observeComposer(doc);
        const measured = measureComposer(doc);
        if (measured != null) setCollapsedHeight(measured);
        return;
      }
      attempts += 1;
      if (attempts <= 25) {
        setupTimerRef.current = window.setTimeout(setup, 150);
      }
    };
    setup();
  }, [
    applyEmbedState,
    measureComposer,
    observeComposer,
    syncEmbeddedTheme,
  ]);

  const handleReturnWorkspace = useCallback(() => {
    const from = (location.state as { from?: unknown } | null)?.from;
    const target =
      typeof from === "string" &&
      from.startsWith("/") &&
      !from.startsWith("/office")
        ? from
        : `/chat/${encodeURIComponent(agentId)}`;
    const url = new URL(target, window.location.origin);
    if (url.pathname.startsWith("/chat/")) {
      url.searchParams.set("openWorkspace", "1");
    }
    navigate(`${url.pathname}${url.search}${url.hash}`);
  }, [agentId, location.state, navigate]);

  // Independent office thread per agent (issue list §4.1): remember the
  // thread created from this panel so returning to Office reattaches to it
  // instead of the main chat's preferred session.
  const [officeThreadId, setOfficeThreadId] = useState<string | null>(() => {
    try {
      return localStorage.getItem(`octop:office-thread:${agentId}`) || null;
    } catch {
      return null;
    }
  });

  const src = publicUrl(
    officeThreadId
      ? `chat/${encodeURIComponent(selectedAgentId)}/${encodeURIComponent(
          officeThreadId,
        )}?embed=1`
      : `chat/${encodeURIComponent(selectedAgentId)}?embed=1&officeEmbed=1`,
  );

  useEffect(() => {
    try {
      setOfficeThreadId(
        localStorage.getItem(`octop:office-thread:${selectedAgentId}`) || null,
      );
    } catch {
      setOfficeThreadId(null);
    }
  }, [selectedAgentId]);

  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.source !== iframeRef.current?.contentWindow) return;
      const data = event.data as {
        type?: unknown;
        agentId?: unknown;
        threadId?: unknown;
      } | null;
      if (data?.type !== "octop:office-thread") return;
      if (
        typeof data.agentId !== "string" ||
        typeof data.threadId !== "string" ||
        data.agentId !== selectedAgentId
      ) {
        return;
      }
      setOfficeThreadId(data.threadId);
      try {
        localStorage.setItem(
          `octop:office-thread:${selectedAgentId}`,
          data.threadId,
        );
      } catch {
        /* storage unavailable */
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [selectedAgentId]);

  const iconBtnStyle = {
    display: "inline-flex",
    alignItems: "center",
    justifyContent: "center",
    gap: 4,
    height: 28,
    padding: "0 8px",
    borderRadius: 8,
    border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
    background: "var(--fn-bg-container, transparent)",
    color: "inherit",
    cursor: "pointer",
    fontSize: 12,
    fontWeight: 500,
    flexShrink: 0,
  } as const;

  return (
    <div
      data-testid="office-floating-chat"
      style={{
        position: "fixed",
        right: 20,
        bottom: 20,
        zIndex: 1300,
        width: collapsed
          ? "min(460px, calc(100vw - 24px))"
          : "min(860px, calc(100vw - 24px))",
        transition: "width 160ms ease",
        display: "flex",
        flexDirection: "column",
        borderRadius: 12,
        overflow: "hidden",
        background: "var(--fn-bg-elevated, #fff)",
        color: "var(--fn-text-primary, #111827)",
        border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
        boxShadow: "0 12px 36px rgba(0, 0, 0, 0.28)",
      }}
    >
      {/* Top bar: expert selector + return-to-workspace + collapse conversation */}
      <div
        data-testid="office-floating-chat-header"
        style={{
          height: 42,
          flexShrink: 0,
          display: "flex",
          alignItems: "center",
          gap: 6,
          padding: "0 10px",
          borderBottom: "1px solid var(--fn-border, rgba(0,0,0,0.08))",
          background: "var(--fn-bg-elevated, #fff)",
          boxSizing: "border-box",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 6,
            flex: 1,
            minWidth: 0,
          }}
        >
          <Bot size={15} style={{ flexShrink: 0, opacity: 0.75 }} />
          <select
            data-testid="office-floating-expert-select"
            aria-label={t("office.selectExpert", "选择专家")}
            title={selectedAgentName}
            value={selectedAgentId}
            onChange={(event) => setSelectedAgentId(event.target.value)}
            style={{
              appearance: "none",
              WebkitAppearance: "none",
              border: 0,
              background: "transparent",
              padding: 0,
              margin: 0,
              font: "inherit",
              fontSize: 13,
              fontWeight: 600,
              color: "inherit",
              cursor: "pointer",
              flex: 1,
              minWidth: 0,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              outline: "none",
            }}
          >
            {agentOptions.map((item) => (
              <option key={item.agent_id} value={item.agent_id}>
                {item.name || item.agent_id}
              </option>
            ))}
            {!agentOptions.some(
              (item) => item.agent_id === selectedAgentId,
            ) && (
              <option value={selectedAgentId}>{selectedAgentName}</option>
            )}
          </select>
          <ChevronDown
            size={14}
            style={{ flexShrink: 0, opacity: 0.55, pointerEvents: "none" }}
          />
        </div>
        <button
          type="button"
          data-testid="office-floating-return-workspace"
          onClick={handleReturnWorkspace}
          aria-label={t("office.returnWorkspace", "返回工作区")}
          title={t("office.returnWorkspace", "返回工作区")}
          style={iconBtnStyle}
        >
          <FolderOpen size={14} />
          <span>{t("office.returnWorkspace", "返回工作区")}</span>
        </button>
        <button
          type="button"
          data-testid="office-floating-chat-toggle"
          onClick={() => setCollapsed((value) => !value)}
          aria-expanded={!collapsed}
          aria-label={
            collapsed
              ? t("office.expandConversation", "展开对话过程")
              : t("office.collapseConversation", "折叠对话过程")
          }
          title={
            collapsed
              ? t("office.expandConversation", "展开对话过程")
              : t("office.collapseConversation", "折叠对话过程")
          }
          style={{ ...iconBtnStyle, width: 28, padding: 0 }}
        >
          {collapsed ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </button>
      </div>

      {/* Middle conversation process (collapsed by default) + bottom composer */}
      <div
        data-testid="office-floating-chat-body"
        data-collapsed={collapsed ? "1" : "0"}
        style={{
          position: "relative",
          width: "100%",
          height: collapsed ? collapsedHeight : EXPANDED_HEIGHT,
          overflow: "hidden",
          background: "var(--fn-bg-elevated, #fff)",
          transition: "height 160ms ease",
        }}
      >
        <iframe
          key={selectedAgentId}
          ref={iframeRef}
          title={`${selectedAgentName} 对话`}
          src={src}
          onLoad={handleIframeLoad}
          style={{
            position: "absolute",
            left: 0,
            bottom: 0,
            width: "100%",
            height: EXPANDED_HEIGHT,
            border: 0,
            display: "block",
            background: "transparent",
          }}
        />
      </div>
    </div>
  );
}
