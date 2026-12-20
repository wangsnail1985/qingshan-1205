import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { publicUrl } from "../../utils/publicUrl";
import { useTheme } from "../../context/ThemeContext";
import PageShell from "../../layouts/PageShell";
import AgentSelector from "../../components/AgentSelector";
import { useAgent } from "../../context/AgentContext";
import WordCraftEditor from "../../components/WordCraftEditor";
import { createUntitledWordDocument } from "../../api/modules/officeDoc";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { ensureWordCraftBootstrap, checkWordCraftAvailable } from "../../utils/wordcraftBootstrap";
import { installWordCraftUiTweaks } from "../../utils/wordcraftUiTweaks";
import FloatingChat from "./FloatingChat";
import styles from "./index.module.less";

const APPS = [
  {
    id: "word",
    label: "Word",
    path: "/office/word",
    glyph: "W",
    gradient: "linear-gradient(145deg, #3b82f6 0%, #1d4ed8 100%)",
  },
  {
    id: "ppt",
    label: "PPT",
    path: "/office/deck",
    glyph: "P",
    gradient: "linear-gradient(145deg, #fb923c 0%, #ea580c 100%)",
  },
  {
    id: "excel",
    label: "Excel",
    path: "/office/grid",
    glyph: "X",
    gradient: "linear-gradient(145deg, #34d399 0%, #047857 100%)",
  },
  {
    id: "pdf",
    label: "PDF",
    path: "/office/pdf",
    glyph: "PDF",
    gradient: "linear-gradient(145deg, #f87171 0%, #b91c1c 100%)",
  },
] as const;

function StandaloneWordCraft() {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  const isDarkRef = useRef(isDark);
  isDarkRef.current = isDark;
  const [ready, setReady] = useState(false);
  const [wcAvailable, setWcAvailable] = useState<boolean | null>(null);
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let alive = true;
    void checkWordCraftAvailable().then((ok) => {
      if (!alive) return;
      setWcAvailable(ok);
      if (ok) {
        void ensureWordCraftBootstrap().finally(() => {
          if (alive) setReady(true);
        });
      }
    });
    return () => {
      alive = false;
    };
  }, []);

  const retryWordCraft = useCallback(() => {
    setWcAvailable(null);
    void checkWordCraftAvailable(true).then((ok) => {
      setWcAvailable(ok);
      if (ok) {
        void ensureWordCraftBootstrap().finally(() => setReady(true));
      }
    });
  }, []);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
      cleanupRef.current = null;
    };
  }, []);

  const applyTheme = useCallback(() => {
    const win = iframeRef.current?.contentWindow as unknown as
      | {
          wordcraft?: {
            execute?: (
              command: string,
              params?: Record<string, unknown>,
            ) => Promise<unknown>;
          };
        }
      | null
      | undefined;
    const api = win?.wordcraft;
    if (!api?.execute) return;
    void Promise.resolve(
      api.execute("ui.theme", {
        value: isDarkRef.current ? "dark" : "light",
      }),
    ).catch(() => {});
  }, []);

  useEffect(() => {
    if (!ready) return;
    applyTheme();
  }, [applyTheme, isDark, ready]);

  const handleLoad = useCallback(() => {
    cleanupRef.current?.();
    cleanupRef.current = null;
    const el = iframeRef.current;
    if (!el) return;
    cleanupRef.current = installWordCraftUiTweaks(el, () => isDarkRef.current);
    applyTheme();
    window.setTimeout(applyTheme, 600);
  }, [applyTheme]);

  if (wcAvailable === false) {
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
        <div style={{ fontSize: 15, fontWeight: 600, color: "var(--fn-text-primary, #111827)" }}>
          {t("office.notInstalledTitle", "WordCraft 编辑器未安装到本服务器")}
        </div>
        <div>
          {t(
            "office.notInstalledHint",
            "请在能访问 GitHub 的机器上运行 scripts/fetch-wordcraft-web.sh，把生成的 wordcraft-web 目录放到服务端数据目录（OCTOP_HOME/wordcraft-web）后重启服务。",
          )}
        </div>
        <button
          type="button"
          onClick={retryWordCraft}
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

  if (!ready) {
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
        加载中…
      </div>
    );
  }

  return (
    <iframe
      ref={iframeRef}
      title="WordCraft"
      src={publicUrl("wordcraft/")}
      onLoad={handleLoad}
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

/**
 * 文档 hub — mirrors the Automation page layout (title, subtitle, expert
 * picker, large content card) and presents the document apps in the card.
 */
export default function OfficePage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const legacyAgent = (params.get("agent") || "").trim();
  const legacyFile = (params.get("file") || "").trim();

  // Keep old /office?agent=&file= links working after the hub took /office.
  if (legacyAgent && legacyFile) {
    return (
      <Navigate
        to={`/office/word?agent=${encodeURIComponent(
          legacyAgent,
        )}&file=${encodeURIComponent(legacyFile)}`}
        replace
      />
    );
  }

  return (
    <PageShell
      title={t("pageShell.office.title", "文档")}
      subtitle={t(
        "pageShell.office.subtitle",
        "AI驱动的文档生成与编辑",
      )}
      agentScoped
      agentBarContent={<AgentSelector variant="dropdown" showLabel={false} />}
      fill
    >
      <div className={styles.hubWrap}>
        <div className={styles.hubGrid}>
          {APPS.map((app) => (
            <button
              key={app.id}
              type="button"
              className={styles.appButton}
              data-testid={`office-app-${app.id}`}
              aria-label={app.label}
              title={app.label}
              onClick={() => navigate(app.path)}
            >
              <span
                className={styles.appTile}
                style={{ background: app.gradient }}
              >
                <span
                  className={
                    app.id === "pdf"
                      ? `${styles.appTileLetter} ${styles.appTilePdf}`
                      : styles.appTileLetter
                  }
                >
                  {app.glyph}
                </span>
              </span>
              <span className={styles.appLabel}>{app.label}</span>
            </button>
          ))}
        </div>
      </div>
    </PageShell>
  );
}

/**
 * WordCraft editor entry.
 *
 * - ``/office/word`` — standalone WordCraft (blank document) with the floating
 *   chat attached to the current expert, so "进入 WordCraft 就有聊天区" holds
 *   even before a workspace file is opened.
 * - ``/office/word?agent=<id>&file=<path>`` — opens a workspace .docx in
 *   WordCraft through the ``?host=parent`` bridge and floats the real chat page
 *   at the bottom-right so AI edits land in the open document.
 */
export function WordOfficePage() {
  const [params] = useSearchParams();
  const currentUser = useCurrentUser();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim();
  const filePath = (params.get("file") || "").trim();
  const isBound = Boolean(agentId && filePath);
  const [draft, setDraft] = useState<{ agentId: string; path: string } | null>(
    null,
  );
  const [draftFailed, setDraftFailed] = useState(false);

  // Standalone entry: create a hidden blank .docx in the active expert's
  // workspace so the floating chat and WordCraft host bridge operate a real
  // file; each open gets a fresh path and conversation.
  useEffect(() => {
    if (isBound || !activeAgentId) {
      setDraft(null);
      setDraftFailed(false);
      return;
    }
    let cancelled = false;
    const token = `${Date.now().toString(36)}-${Math.random()
      .toString(36)
      .slice(2, 8)}`;
    const path = `/.octop/untitled/${token}/未命名.docx`;
    setDraft(null);
    setDraftFailed(false);
    void createUntitledWordDocument(activeAgentId, path)
      .then((res) => {
        if (cancelled) return;
        setDraft({ agentId: activeAgentId, path: res.path || path });
      })
      .catch(() => {
        if (!cancelled) setDraftFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, [isBound, activeAgentId]);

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
        <WordCraftEditor
          agentId={agentId}
          path={filePath}
          author={currentUser?.username}
        />
        <FloatingChat agentId={agentId} docKey={`file:${filePath}`} />
      </div>
    );
  }

  if (activeAgentId && draft) {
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
        <WordCraftEditor
          key={`${draft.agentId}:${draft.path}`}
          agentId={draft.agentId}
          path={draft.path}
          author={currentUser?.username}
        />
        <FloatingChat
          agentId={activeAgentId}
          docKey={`file:${draft.path}`}
        />
      </div>
    );
  }

  if (activeAgentId && !draftFailed) {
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
      }}
    >
      <StandaloneWordCraft />
      {activeAgentId ? <FloatingChat agentId={activeAgentId} docKey="untitled:word" /> : null}
    </div>
  );
}

/** Placeholder app entries (DeckCraft / GridCraft / PdfCraft): blank page for now. */
export function OfficeBlankPage() {
  return (
    <div
      data-testid="office-app-blank"
      style={{
        flex: 1,
        minHeight: 0,
        width: "100%",
        height: "100%",
        background: "var(--fn-bg-elevated, #fff)",
      }}
    />
  );
}
