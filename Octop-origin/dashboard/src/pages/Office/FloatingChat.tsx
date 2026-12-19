/**
 * FloatingChat — the real Chat page embedded at the bottom-right of Office.
 *
 * It frames ``/chat/<agentId>?embed=1`` (same origin, Chrome-less embed mode:
 * MainLayout drops the global navigation and ChatPage renders its own expert /
 * session sidebar plus the original message list + composer). Default state is
 * collapsed: only the bottom composer strip stays visible; the expert picker and
 * conversation display appear after the user expands it via the floating toggle.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ChevronDown, ChevronUp } from "lucide-react";

import { useAgent } from "../../context/AgentContext";
import { publicUrl } from "../../utils/publicUrl";

const PANEL_HEIGHT = "min(560px, calc(100vh - 110px))";

export default function FloatingChat({ agentId }: { agentId: string }) {
  const { t } = useTranslation();
  const { agents } = useAgent();
  const agentName =
    agents.find((item) => item.agent_id === agentId)?.name || agentId;

  const [collapsed, setCollapsed] = useState(true);
  const [collapsedHeight, setCollapsedHeight] = useState(190);
  const iframeRef = useRef<HTMLIFrameElement>(null);

  const applyEmbedState = useCallback((isCollapsed: boolean) => {
    const iframe = iframeRef.current;
    const doc = iframe?.contentDocument;
    if (!iframe || !doc) return;
    doc.documentElement.setAttribute(
      "data-office-embed-collapsed",
      isCollapsed ? "1" : "0",
    );
    if (!isCollapsed) return;
    const measure = () => {
      const composer =
        doc.querySelector('[class*="chatInput"]') ??
        doc.querySelector("textarea");
      if (!composer) return;
      const rect = composer.getBoundingClientRect();
      const height = Math.round(iframe.clientHeight - rect.top + 4);
      if (Number.isFinite(height) && height > 0) {
        setCollapsedHeight(Math.max(150, Math.min(300, height)));
      }
    };
    measure();
    window.setTimeout(measure, 120);
    window.setTimeout(measure, 400);
  }, []);

  useEffect(() => {
    applyEmbedState(collapsed);
  }, [applyEmbedState, collapsed]);

  const src = publicUrl(`chat/${encodeURIComponent(agentId)}?embed=1`);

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
        height: collapsed ? collapsedHeight : PANEL_HEIGHT,
        transition: "width 160ms ease, height 160ms ease",
      }}
    >
      <button
        type="button"
        data-testid="office-floating-chat-toggle"
        onClick={() => setCollapsed((value) => !value)}
        aria-label={
          collapsed
            ? t("office.expandChat", "展开对话")
            : t("office.collapseChat", "收起对话")
        }
        title={
          collapsed
            ? t("office.expandChat", "展开对话")
            : t("office.collapseChat", "收起对话")
        }
        style={{
          position: "absolute",
          right: 0,
          top: -34,
          height: 28,
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          padding: "0 10px",
          borderRadius: 999,
          border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
          background: "var(--fn-bg-elevated, #fff)",
          color: "var(--fn-text, #111827)",
          boxShadow: "0 4px 14px rgba(0,0,0,0.18)",
          cursor: "pointer",
          fontSize: 12,
          fontWeight: 600,
        }}
      >
        <span
          style={{
            maxWidth: 200,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
        >
          {agentName}
        </span>
        {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
      </button>
      <div
        style={{
          position: "relative",
          width: "100%",
          height: "100%",
          borderRadius: 12,
          overflow: "hidden",
          background: "var(--fn-bg-elevated, #fff)",
          border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
          boxShadow: "0 12px 36px rgba(0,0,0,0.28)",
        }}
      >
        <iframe
          ref={iframeRef}
          title={`${agentName} 对话`}
          src={src}
          onLoad={() => applyEmbedState(collapsed)}
          style={{
            position: "absolute",
            left: 0,
            bottom: 0,
            width: "100%",
            height: PANEL_HEIGHT,
            border: 0,
            display: "block",
            background: "transparent",
          }}
        />
      </div>
    </div>
  );
}
