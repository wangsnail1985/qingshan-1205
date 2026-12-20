/**
 * DeckCraft / GridCraft / PdfCraft entries — mirror WordOfficePage:
 *
 * - ``/office/<app>`` — standalone ArtCraft WASM app (blank/sample) with the
 *   floating chat attached to the active expert.
 * - ``/office/<app>?agent=<id>&file=<path>`` — opens the workspace file in
 *   the same-origin iframe through its `?host=parent` bridge and floats the
 *   real chat page so AI tools and manual edits converge on the same file.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { useAgent } from "../../context/AgentContext";
import { useTheme } from "../../context/ThemeContext";
import CraftEditor from "../../components/CraftEditor";
import { createUntitledDocument } from "../../api/modules/officeDoc";
import FloatingChat from "./FloatingChat";
import { publicUrl } from "../../utils/publicUrl";
import {
  CRAFT_FETCH_HINTS,
  CRAFT_LABELS,
  applyCraftSetup,
  applyCraftTheme,
  checkCraftAvailable,
  isCraftApiReady,
  prepareCraftStorage,
  seedDeckCraftFont,
  type CraftApp,
} from "../../utils/craftApps";
import { installCraftUiTweaks } from "../../utils/craftUiTweaks";

type BoundCraft = Exclude<CraftApp, "wordcraft">;

function StandaloneCraft({
  craft,
  query,
}: {
  craft: BoundCraft;
  query?: string;
}) {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  const appLabel = CRAFT_LABELS[craft];
  const [available, setAvailable] = useState<boolean | null>(null);
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const isDarkRef = useRef(isDark);
  isDarkRef.current = isDark;
  const fontBootedRef = useRef(false);
  const tweaksCleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let alive = true;
    prepareCraftStorage(craft, isDarkRef.current);
    void checkCraftAvailable(craft).then((ok) => {
      if (alive) setAvailable(ok);
    });
    return () => {
      alive = false;
    };
  }, [craft]);

  const installTweaks = useCallback(() => {
    const el = iframeRef.current;
    if (!el) return;
    tweaksCleanupRef.current?.();
    tweaksCleanupRef.current = null;
    try {
      tweaksCleanupRef.current = installCraftUiTweaks(
        el,
        craft,
        () => isDarkRef.current,
      );
    } catch {
      /* iframe document not ready */
    }
  }, [craft]);

  useEffect(() => {
    return () => {
      tweaksCleanupRef.current?.();
      tweaksCleanupRef.current = null;
    };
  }, []);

  // Push the host's resolved light/dark theme into the standalone app as soon
  // as its control API is ready (PdfCraft installs it after posting ready).
  useEffect(() => {
    if (!available) return;
    let stopped = false;
    fontBootedRef.current = false;
    const tick = () => {
      if (stopped) return;
      const win = iframeRef.current?.contentWindow;
      if (win && isCraftApiReady(win, craft)) {
        stopped = true;
        void (async () => {
          if (craft === "deckcraft" && !fontBootedRef.current) {
            fontBootedRef.current = true;
            await seedDeckCraftFont(win);
          }
          await applyCraftSetup(win, craft);
          applyCraftTheme(win, craft, isDarkRef.current);
        })();
        return;
      }
      window.setTimeout(tick, 250);
    };
    tick();
    return () => {
      stopped = true;
    };
  }, [available, craft]);

  // Re-apply immediately when the system (or host preference) flips mode.
  useEffect(() => {
    if (!available) return;
    applyCraftTheme(iframeRef.current?.contentWindow, craft, isDark);
  }, [available, craft, isDark]);

  const retry = useCallback(() => {
    setAvailable(null);
    void checkCraftAvailable(craft, true).then((ok) => setAvailable(ok));
  }, [craft]);

  if (available === false) {
    return (
      <div
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 10,
          padding: "0 32px",
          textAlign: "center",
          color: "var(--fn-text-secondary, rgba(0,0,0,0.6))",
          fontSize: 13,
          lineHeight: 1.7,
        }}
      >
        <div
          style={{
            fontSize: 15,
            fontWeight: 600,
            color: "var(--fn-text-primary, #111827)",
          }}
        >
          {t("office.craftNotInstalledTitle", "{{app}} 编辑器未安装到本服务器", {
            app: appLabel,
          })}
        </div>
        <div>
          {t(
            "office.craftNotInstalledHint",
            "请在能访问 GitHub 的机器上运行 {{script}}，把生成的目录放到服务端数据目录后重启服务。",
            { script: CRAFT_FETCH_HINTS[craft] },
          )}
        </div>
        <button
          type="button"
          onClick={retry}
          style={{
            border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
            background: "transparent",
            color: "inherit",
            borderRadius: 6,
            padding: "4px 14px",
            cursor: "pointer",
          }}
        >
          {t("common.retry", "重试")}
        </button>
      </div>
    );
  }

  if (!available) {
    return (
      <div
        style={{
          flex: 1,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--fn-text-tertiary, rgba(0,0,0,0.45))",
          fontSize: 13,
        }}
      >
        {t("office.loading", "加载中…")}
      </div>
    );
  }

  const queryParts: string[] = [];
  if (query) queryParts.push(query);
  if (craft === "pdfcraft") {
    // Open a blank A4 PDF directly: PdfCraft's home/welcome page is hidden and
    // entering /office/pdf lands in a new blank document ready to annotate.
    queryParts.push(
      `file=${encodeURIComponent(publicUrl("pdfcraft/未命名.pdf"))}`,
    );
    queryParts.push("control");
  }
  const src = `${publicUrl(`${craft}/`)}${queryParts.length ? `?${queryParts.join("&")}` : ""}`;
  return (
    <iframe
      ref={iframeRef}
      title={appLabel}
      src={src}
      onLoad={installTweaks}
      style={{
        flex: 1,
        width: "100%",
        minHeight: 0,
        border: 0,
        display: "block",
        background: "#e6e6e6",
      }}
      allow="fullscreen; clipboard-read; clipboard-write"
      allowFullScreen
    />
  );
}

const UNTITLED_EXT: Record<BoundCraft, string> = {
  deckcraft: ".pptx",
  gridcraft: ".xlsx",
  pdfcraft: ".pdf",
};

function CraftOfficePage({
  craft,
  standaloneQuery,
}: {
  craft: BoundCraft;
  standaloneQuery?: string;
}) {
  const [params] = useSearchParams();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim();
  const filePath = (params.get("file") || "").trim();
  const chatAgentId = agentId || activeAgentId || "";
  const isBound = Boolean(agentId && filePath);
  const [draft, setDraft] = useState<{ agentId: string; path: string } | null>(
    null,
  );
  const [draftFailed, setDraftFailed] = useState(false);

  // Standalone entry (no workspace file): create a hidden blank draft in the
  // active expert's workspace so the floating chat (office tools) and the host
  // bridge operate a real file. Each open gets a fresh path and conversation.
  useEffect(() => {
    if (isBound || !chatAgentId) {
      setDraft(null);
      setDraftFailed(false);
      return;
    }
    let cancelled = false;
    const token = `${Date.now().toString(36)}-${Math.random()
      .toString(36)
      .slice(2, 8)}`;
    const path = `/.octop/untitled/${token}/未命名${UNTITLED_EXT[craft]}`;
    setDraft(null);
    setDraftFailed(false);
    void createUntitledDocument(chatAgentId, path)
      .then((res) => {
        if (cancelled) return;
        setDraft({ agentId: chatAgentId, path: res.path || path });
      })
      .catch(() => {
        if (!cancelled) setDraftFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [isBound, chatAgentId, craft, agentId, filePath]);

  if (isBound) {
    return (
      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
          background: "var(--fn-bg-layout, #f5f5f5)",
          position: "relative",
        }}
      >
        <CraftEditor craft={craft} agentId={agentId} path={filePath} />
        <FloatingChat agentId={agentId} docKey={`file:${filePath}`} />
      </div>
    );
  }

  if (chatAgentId && draft) {
    return (
      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
          background: "var(--fn-bg-layout, #f5f5f5)",
          position: "relative",
        }}
      >
        <CraftEditor
          key={`${draft.agentId}:${draft.path}`}
          craft={craft}
          agentId={draft.agentId}
          path={draft.path}
        />
        <FloatingChat
          agentId={chatAgentId}
          docKey={`file:${draft.path}`}
        />
      </div>
    );
  }

  if (chatAgentId && !draftFailed) {
    return (
      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--fn-text-tertiary, rgba(0,0,0,0.45))",
          fontSize: 13,
          background: "var(--fn-bg-layout, #f5f5f5)",
        }}
      >
        正在新建空白文档…
      </div>
    );
  }

  return (
    <div
      style={{
        flex: 1,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
        background: "#e6e6e6",
        position: "relative",
        overflow: "hidden",
      }}
    >
      <StandaloneCraft craft={craft} query={standaloneQuery} />
      {chatAgentId ? <FloatingChat agentId={chatAgentId} docKey={`untitled:${craft}`} /> : null}
    </div>
  );
}

export function DeckPage() {
  return <CraftOfficePage craft="deckcraft" standaloneQuery="blank" />;
}

export function GridPage() {
  return <CraftOfficePage craft="gridcraft" />;
}

export function PdfPage() {
  return <CraftOfficePage craft="pdfcraft" />;
}
