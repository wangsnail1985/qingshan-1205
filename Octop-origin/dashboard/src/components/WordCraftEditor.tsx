/**
 * WordCraftEditor — embeds the bundled WordCraft web app (WASM) inside a
 * same-origin iframe and bridges its files to a qingshan workspace file.
 *
 * Protocol (?host=parent, see WordCraft HOSTING.md):
 *   iframe -> parent: wordcraft:ready { version, appVersion }
 *   parent -> iframe: wordcraft:open  { name, bytes }
 *   iframe -> parent: wordcraft:save  { name, saveAs, bytes }
 *   iframe -> parent: wordcraft:dirty { dirty }
 *   iframe -> parent: wordcraft:failed { error }
 *
 * The workspace file stays the single source of truth: saves go through
 * PUT /agents/{id}/workspace/binary (optional expected_sha256 guard), and a
 * 2.5s stat poll reloads the editor when the chat agent (office_update_docx)
 * or another window changes the file.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { useTranslation } from "react-i18next";

import { getApiUrl } from "../api/config";
import { getAuthToken, requestBlob } from "../api/request";
import { useTheme } from "../context/ThemeContext";
import { withFromWorkspace } from "../utils/fromWorkspace";
import { publicUrl } from "../utils/publicUrl";
import {
  clearActiveWordCraftDoc,
  clearActiveWordCraftSelectionReader,
  setActiveWordCraftDoc,
  setActiveWordCraftSelectionReader,
  type WordCraftSelection,
} from "../utils/activeWordCraftDoc";
import { ensureWordCraftBootstrap, checkWordCraftAvailable } from "../utils/wordcraftBootstrap";
import { scheduleWordcraftTask } from "../utils/wordcraftScheduler";
import { installWordCraftUiTweaks } from "../utils/wordcraftUiTweaks";

interface WordCraftDocInspectResult {
  selection?: {
    text?: string;
    anchor?: unknown;
    focus?: unknown;
  };
}

interface WordCraftUiInspectResult {
  dirty?: boolean;
  documents?: Array<{
    id?: number;
    active?: boolean;
    path?: string | null;
    title?: string;
    dirty?: boolean;
  }>;
}

interface WordCraftPageApi {
  docInspect?: (
    params: Record<string, unknown>,
  ) => Promise<WordCraftDocInspectResult>;
  uiInspect?: (
    params: Record<string, unknown>,
  ) => Promise<WordCraftUiInspectResult>;
  execute?: (
    command: string,
    params?: Record<string, unknown>,
  ) => Promise<unknown>;
}

export interface WordCraftEditorProps {
  agentId: string;
  /** Workspace file path (workspace-relative, leading '/', or host-absolute). */
  path: string;
  /** Name signed on comments / tracked changes inside WordCraft. */
  author?: string;
  className?: string;
  style?: CSSProperties;
}

interface WordCraftSaveMessage {
  type: "wordcraft:save";
  name?: string;
  saveAs?: boolean;
  bytes?: ArrayBuffer | Uint8Array;
}

function toWorkspaceRel(raw: string, agentId: string): string {
  let p = (raw || "").trim().replace(/\\/g, "/");
  if (p.toLowerCase().startsWith("file://")) p = p.slice(7);
  const lower = p.toLowerCase();
  const id = agentId.toLowerCase();
  for (const marker of [
    `/.octop/agents/${id}/`,
    `.octop/agents/${id}/`,
    `/.octop/workspaces/${id}/`,
    `.octop/workspaces/${id}/`,
  ]) {
    const idx = lower.lastIndexOf(marker);
    if (idx >= 0) {
      p = p.slice(idx + marker.length);
      break;
    }
  }
  return p.replace(/^\/+/, "");
}

function basename(rel: string): string {
  return rel.split("/").filter(Boolean).pop() || "document.docx";
}

function safeFileName(name: string): string {
  return name.replace(/[\\/]/g, "_").trim() || "document.docx";
}

function siblingRel(rel: string, name: string): string {
  const safe = safeFileName(name);
  const cut = rel.lastIndexOf("/");
  return cut >= 0 ? `${rel.slice(0, cut)}/${safe}` : safe;
}

async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  try {
    if (!globalThis.crypto?.subtle) return "";
    const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  } catch {
    return "";
  }
}

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getAuthToken();
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...extra,
  };
}

export default function WordCraftEditor({
  agentId,
  path,
  author,
  className,
  style,
}: WordCraftEditorProps) {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  const initialRel = useMemo(
    () => toWorkspaceRel(path, agentId),
    [path, agentId],
  );
  const [currentRel, setCurrentRel] = useState(initialRel);
  const relRef = useRef(initialRel);

  const iframeRef = useRef<HTMLIFrameElement>(null);
  const iframeReadyRef = useRef(false);
  const pendingBytesRef = useRef<ArrayBuffer | null>(null);
  const currentHashRef = useRef("");
  const dirtyRef = useRef(false);
  const savingRef = useRef(false);
  const loadingRef = useRef(false);

  const [status, setStatus] = useState<"loading" | "ready" | "error">(
    "loading",
  );
  const [bootReady, setBootReady] = useState(false);
  const tweaksCleanupRef = useRef<(() => void) | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [externalChange, setExternalChange] = useState(false);
  // True while the WordCraft canvas is showing a different document than the
  // workspace file bound to this editor (e.g. an untitled "Document1" created
  // inside WordCraft). Chat must not claim to edit the bound file meanwhile.
  const [activeDocUnbound, setActiveDocUnbound] = useState(false);
  const [activeDocLabel, setActiveDocLabel] = useState("");
  const boundRef = useRef(true);
  // Legacy binary .doc: WordCraft can import it but nothing can save back to
  // that format, so AI writes are refused — nudge the user to Save As .docx.
  const isLegacyDoc = /\.doc$/i.test(currentRel);
  // Whether the server serves the WordCraft static build at all (§2.6). When
  // false we show a setup hint instead of an iframe rendering a bare 404.
  const [wcAvailable, setWcAvailable] = useState<boolean | null>(null);
  // "保留我的修改" (issue §1.2): remember the on-disk sha the user chose to
  // keep working past, so the conflict banner stays quiet until the file
  // changes again (another AI write) or the user saves over it.
  const externalShaRef = useRef("");
  const dismissedExternalShaRef = useRef("");

  const iframeSrc = useMemo(() => {
    const params = new URLSearchParams({ host: "parent" });
    if (author) params.set("author", author);
    return `${publicUrl("wordcraft/")}?${params.toString()}`;
  }, [author]);

  const fetchFile = useCallback(
    async (rel: string): Promise<ArrayBuffer> => {
      const blob = await requestBlob(
        withFromWorkspace(
          `/agents/${agentId}/workspace/download?path=${encodeURIComponent(`/${rel}`)}`,
        ),
      );
      return blob.arrayBuffer();
    },
    [agentId],
  );

  const postOpen = useCallback((bytes: ArrayBuffer, name: string) => {
    const win = iframeRef.current?.contentWindow;
    if (!win) return;
    win.postMessage({ type: "wordcraft:open", name, bytes }, window.location.origin);
  }, []);

  const loadFile = useCallback(
    async (opts?: { silent?: boolean }): Promise<boolean> => {
      if (loadingRef.current) return false;
      loadingRef.current = true;
      if (!opts?.silent) {
        setStatus("loading");
        setError(null);
      }
      try {
        const rel = relRef.current;
        const bytes = await fetchFile(rel);
        const hash = await sha256Hex(bytes);
        currentHashRef.current = hash;
        pendingBytesRef.current = bytes;
        setExternalChange(false);
        if (iframeReadyRef.current) {
          postOpen(bytes, basename(rel));
          setStatus("ready");
        }
        return true;
      } catch (err) {
        setStatus("error");
        setError(err instanceof Error ? err.message : String(err));
        return false;
      } finally {
        loadingRef.current = false;
      }
    },
    [fetchFile, postOpen],
  );

  const reload = useCallback(async () => {
    if (
      dirtyRef.current &&
      !window.confirm(
        t("office.discardConfirm", "放弃未保存的修改并重新加载？"),
      )
    ) {
      return;
    }
    setNotice(null);
    dismissedExternalShaRef.current = "";
    const ok = await loadFile({ silent: true });
    if (ok) setNotice(t("office.reloaded", "已重新加载"));
  }, [loadFile, t]);

  /** Keep editing past the AI write without reloading (issue §1.2). */
  const keepLocalEdits = useCallback(() => {
    dismissedExternalShaRef.current = externalShaRef.current;
    setExternalChange(false);
  }, []);

  const handleSave = useCallback(
    async (data: WordCraftSaveMessage) => {
      const raw = data.bytes;
      const bytes =
        raw instanceof Uint8Array
          ? raw.slice().buffer
          : raw instanceof ArrayBuffer
            ? raw
            : null;
      if (!bytes) return;

      const sourceRel = relRef.current;
      const sourceBase = basename(sourceRel);
      const incomingName = safeFileName(data.name || sourceBase);
      const sameFile = incomingName.toLowerCase() === sourceBase.toLowerCase();
      const targetRel = sameFile
        ? sourceRel
        : siblingRel(sourceRel, incomingName);

      savingRef.current = true;
      setSaving(true);
      setError(null);
      try {
        const query = [`path=${encodeURIComponent(`/${targetRel}`)}`];
        if (sameFile && currentHashRef.current) {
          query.push(
            `expected_sha256=${encodeURIComponent(currentHashRef.current)}`,
          );
        }
        const response = await fetch(
          getApiUrl(`/agents/${agentId}/workspace/binary?${query.join("&")}`),
          {
            method: "PUT",
            headers: authHeaders({
              "Content-Type": "application/octet-stream",
            }),
            body: bytes,
          },
        );
        if (!response.ok) {
          if (response.status === 409) {
            setExternalChange(true);
            throw new Error(
              t(
                "office.conflict",
                "文件已被 AI 或其他窗口修改，请重新加载后再保存",
              ),
            );
          }
          const text = await response.text().catch(() => "");
          throw new Error(
            `${t("office.saveFailed", "保存失败")}: ${response.status} ${text}`,
          );
        }
        const out = (await response.json().catch(() => ({}))) as {
          sha256?: string;
        };
        const newHash = out.sha256 || (await sha256Hex(bytes));
        if (sameFile) {
          currentHashRef.current = newHash;
        } else if (data.saveAs) {
          // Save As: the saved file becomes this editor's document.
          currentHashRef.current = newHash;
          relRef.current = targetRel;
          setCurrentRel(targetRel);
          boundRef.current = true;
          setActiveDocUnbound(false);
          setActiveDocLabel("");
          setExternalChange(false);
          try {
            const url = new URL(window.location.href);
            if (url.pathname.startsWith("/office")) {
              url.searchParams.set("agent", agentId);
              url.searchParams.set("file", `/${targetRel}`);
              window.history.replaceState(
                window.history.state,
                "",
                `${url.pathname}${url.search}`,
              );
            }
          } catch {
            /* ignore URL update failures */
          }
        }
        dirtyRef.current = false;
        setDirty(false);
        setExternalChange(false);
        setNotice(t("office.saved", "已保存到工作区"));
        setSavedTick((n) => n + 1);
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        savingRef.current = false;
        setSaving(false);
      }
    },
    [agentId, t],
  );

  // Latest save handler for the stable window message listener.
  const handleSaveRef = useRef(handleSave);
  handleSaveRef.current = handleSave;

  // Expose the open document so chat turns pass office_document to the agent.
  // Only bind chat to it while WordCraft is actually showing this workspace file.
  useEffect(() => {
    if (!agentId || !currentRel || activeDocUnbound) return;
    const docPath = `/${currentRel}`;
    setActiveWordCraftDoc({
      agentId,
      path: docPath,
      name: basename(currentRel),
    });
    return () => clearActiveWordCraftDoc(agentId, docPath);
  }, [agentId, currentRel, activeDocUnbound]);

  // Read the editor's live selection through its page command API.
  const readSelection = useCallback(async (): Promise<WordCraftSelection | null> => {
    const api = (
      iframeRef.current?.contentWindow as unknown as
        | { wordcraft?: WordCraftPageApi }
        | null
        | undefined
    )?.wordcraft;
    if (!api?.docInspect) return null;
    const result = await api.docInspect({});
    const sel = result?.selection;
    if (!sel || typeof sel.text !== "string" || !sel.text.trim()) return null;
    const samePos = (a: unknown, b: unknown): boolean => {
      if (!a || !b || typeof a !== "object" || typeof b !== "object") {
        return false;
      }
      const pa = a as { story?: unknown; path?: unknown; off?: unknown };
      const pb = b as { story?: unknown; path?: unknown; off?: unknown };
      return (
        pa.story === pb.story &&
        pa.off === pb.off &&
        JSON.stringify(pa.path) === JSON.stringify(pb.path)
      );
    };
    // A collapsed caret is not a selection.
    if (samePos(sel.anchor, sel.focus)) return null;
    return { text: sel.text, anchor: sel.anchor, focus: sel.focus };
  }, []);

  useEffect(() => {
    if (!agentId || activeDocUnbound) return;
    setActiveWordCraftSelectionReader(agentId, readSelection);
    return () => clearActiveWordCraftSelectionReader(agentId, readSelection);
  }, [agentId, readSelection, activeDocUnbound]);

  // WordCraft follows the host app's resolved light/dark theme (system or user choice).
  const isDarkRef = useRef(isDark);
  isDarkRef.current = isDark;
  const applyWordCraftTheme = useCallback((dark: boolean) => {
    const api = (
      iframeRef.current?.contentWindow as unknown as
        | {
            wordcraft?: {
              execute?: (
                command: string,
                params?: Record<string, unknown>,
              ) => Promise<unknown>;
            };
          }
        | null
        | undefined
    )?.wordcraft;
    if (!api?.execute) return;
    void Promise.resolve(
      api.execute("ui.theme", { value: dark ? "dark" : "light" }),
    ).catch(() => {});
  }, []);

  useEffect(() => {
    if (iframeReadyRef.current) applyWordCraftTheme(isDark);
  }, [applyWordCraftTheme, isDark]);

  // Seed WordCraft prefs + CJK font before its iframe starts.
  useEffect(() => {
    let alive = true;
    void checkWordCraftAvailable().then((ok) => {
      if (!alive) return;
      setWcAvailable(ok);
      if (ok) {
        void ensureWordCraftBootstrap().finally(() => {
          if (alive) setBootReady(true);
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
        void ensureWordCraftBootstrap().finally(() => setBootReady(true));
      }
    });
  }, []);

  useEffect(() => {
    return () => {
      tweaksCleanupRef.current?.();
      tweaksCleanupRef.current = null;
    };
  }, []);

  const installTweaks = useCallback(() => {
    tweaksCleanupRef.current?.();
    tweaksCleanupRef.current = null;
    const el = iframeRef.current;
    if (!el) return;
    try {
      tweaksCleanupRef.current = installWordCraftUiTweaks(el, () => isDarkRef.current);
    } catch {
      /* iframe not ready yet; the ready message retries */
    }
  }, []);

  // Initial / path-change load.
  useEffect(() => {
    relRef.current = initialRel;
    setCurrentRel(initialRel);
    iframeReadyRef.current = false;
    pendingBytesRef.current = null;
    currentHashRef.current = "";
    dirtyRef.current = false;
    setDirty(false);
    setExternalChange(false);
    setNotice(null);
    setSavedTick(0);
    setStatus("loading");
    boundRef.current = true;
    setActiveDocUnbound(false);
    setActiveDocLabel("");
    void loadFile();
  }, [initialRel, loadFile]);

  // WordCraft postMessage bridge.
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.source !== iframeRef.current?.contentWindow) return;
      const data = event.data as { type?: string; [key: string]: unknown } | null;
      if (!data || typeof data.type !== "string") return;
      switch (data.type) {
        case "wordcraft:ready": {
          iframeReadyRef.current = true;
          applyWordCraftTheme(isDarkRef.current);
          installTweaks();
          if (pendingBytesRef.current) {
            postOpen(pendingBytesRef.current, basename(relRef.current));
            setStatus("ready");
          } else {
            void loadFile();
          }
          break;
        }
        case "wordcraft:dirty":
          dirtyRef.current = !!data.dirty;
          setDirty(!!data.dirty);
          break;
        case "wordcraft:failed":
          setStatus("error");
          setError(String(data.error ?? "WordCraft failed to start"));
          break;
        case "wordcraft:save":
          void handleSaveRef.current(data as unknown as WordCraftSaveMessage);
          break;
        default:
          break;
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [applyWordCraftTheme, installTweaks, loadFile, postOpen]);

  // Switch WordCraft back to this editor's workspace document.
  const activateWorkspaceDoc = useCallback(async () => {
    const api = (
      iframeRef.current?.contentWindow as unknown as
        | { wordcraft?: WordCraftPageApi }
        | null
        | undefined
    )?.wordcraft;
    if (!api?.uiInspect) {
      await loadFile({ silent: true });
      return;
    }
    try {
      const res = await Promise.race([
        api.uiInspect({}),
        new Promise<null>((resolve) =>
          window.setTimeout(() => resolve(null), 800),
        ),
      ]);
      const expected = basename(relRef.current).toLowerCase();
      const match = (res?.documents || []).find(
        (doc) =>
          doc.path &&
          basename(String(doc.path)).toLowerCase() === expected &&
          doc.id != null,
      );
      if (match?.id != null && api.execute) {
        await api.execute("view.switchWindows", { id: match.id });
        boundRef.current = true;
        setActiveDocUnbound(false);
        setActiveDocLabel("");
        setExternalChange(false);
        return;
      }
    } catch {
      /* fall through to loading the file again */
    }
    await loadFile({ silent: true });
  }, [loadFile]);

  // Poll the workspace file; reload automatically when clean, prompt when dirty.
  useEffect(() => {
    const runPoll = () => {
      if (loadingRef.current || savingRef.current) {
        return;
      }
      if (!currentHashRef.current) return;
      void (async () => {
        try {
          // First check which WordCraft document is actually on screen: after
          // File > New/Open inside WordCraft the active canvas doc can differ
          // from the workspace file bound to this editor.
          const api = (
            iframeRef.current?.contentWindow as unknown as
              | { wordcraft?: WordCraftPageApi }
              | null
              | undefined
          )?.wordcraft;
          if (api?.uiInspect) {
            const ui = await Promise.race([
              api.uiInspect({}),
              new Promise<null>((resolve) =>
                window.setTimeout(() => resolve(null), 800),
              ),
            ]);
            const active = ui?.documents?.find((doc) => doc.active);
            if (active) {
              const expected = basename(relRef.current).toLowerCase();
              const activePath = active.path
                ? basename(String(active.path)).toLowerCase()
                : "";
              const isBound = !!activePath && activePath === expected;
              if (isBound !== boundRef.current) {
                boundRef.current = isBound;
                setActiveDocUnbound(!isBound);
                setActiveDocLabel(
                  isBound
                    ? ""
                    : active.title ||
                        basename(String(active.path || "")) ||
                        "未命名文档",
                );
                if (!isBound) setExternalChange(false);
              }
              if (typeof ui?.dirty === "boolean") {
                dirtyRef.current = ui.dirty;
                setDirty(ui.dirty);
              }
            }
          }
          const rel = relRef.current;
          const response = await fetch(
            getApiUrl(
              `/agents/${agentId}/workspace/stat?path=${encodeURIComponent(`/${rel}`)}&from_workspace=true`,
            ),
            { headers: authHeaders() },
          );
          if (!response.ok) return;
          const info = (await response.json()) as {
            exists?: boolean;
            sha256?: string;
          };
          if (!info.exists || !info.sha256) return;
          if (info.sha256 === currentHashRef.current) return;
          // The canvas shows a different (untitled/other) document: leave the
          // workspace file untouched and wait until the bound file is active.
          if (!boundRef.current) return;
          if (dirtyRef.current) {
            externalShaRef.current = info.sha256;
            // Quiet while the user chose to keep their edits over this exact
            // on-disk version; re-arm when AI writes a different version.
            if (info.sha256 !== dismissedExternalShaRef.current) {
              setExternalChange(true);
            }
            return;
          }
          const bytes = await fetchFile(rel);
          const hash = await sha256Hex(bytes);
          if (hash && hash === currentHashRef.current) return;
          currentHashRef.current = hash || info.sha256;
          pendingBytesRef.current = bytes;
          if (iframeReadyRef.current) {
            postOpen(bytes, basename(rel));
          }
          setExternalChange(false);
          setNotice(t("office.aiReloaded", "检测到文件更新（AI/外部修改），已自动刷新"));
        } catch {
          /* transient poll errors are ignored */
        }
      })();
    };
    // Single shared scheduler (issue §5.1): paused entirely while hidden.
    return scheduleWordcraftTask({
      key: "wc-editor-stat",
      everyMs: 1500,
      skipHidden: true,
      fn: runPoll,
    });
  }, [agentId, fetchFile, postOpen, t]);

  return (
    <div
      className={className}
      data-wc-status={status}
      data-wc-saved={savedTick}
      data-wc-dirty={dirty}
      data-wc-saving={saving}
      data-wc-bound={activeDocUnbound ? "0" : "1"}
      style={{
        position: "relative",
        display: "flex",
        flexDirection: "column",
        flex: 1,
        minHeight: 0,
        height: "100%",
        width: "100%",
        ...style,
      }}
    >
      {(externalChange || error || notice || activeDocUnbound || isLegacyDoc) && (
        <div
          style={{
            position: "absolute",
            top: 8,
            left: "50%",
            transform: "translateX(-50%)",
            zIndex: 30,
            display: "flex",
            alignItems: "center",
            gap: 8,
            maxWidth: "calc(100% - 24px)",
            padding: "5px 10px",
            borderRadius: 8,
            fontSize: 12,
            boxShadow: "0 4px 16px rgba(0,0,0,0.16)",
            color: error
              ? "#cf1322"
              : activeDocUnbound || isLegacyDoc
                ? "#0958d9"
                : externalChange
                  ? "#ad6800"
                  : "inherit",
            background: error
              ? "rgba(255,77,79,0.1)"
              : activeDocUnbound || isLegacyDoc
                ? "rgba(22,119,255,0.12)"
                : externalChange
                  ? "rgba(250,173,20,0.16)"
                  : "rgba(82,196,26,0.12)",
          }}
        >
          <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>
            {error ??
              (activeDocUnbound
                ? `当前编辑器显示的不是工作区文档「${activeDocLabel || "未命名文档"}」，悬浮聊天不会写入 /${currentRel}。`
                : isLegacyDoc
                  ? t(
                      "office.legacyDoc",
                      "旧版 .doc 仅支持导入：AI 可读取但无法写回。请通过 文件 › 另存为 保存为 .docx 后再让 AI 编辑。",
                    )
                  : externalChange
                    ? t(
                        "office.externalChanged",
                        "文件已被 AI 或其他窗口修改；当前有未保存的修改，重新加载会丢弃它们。",
                      )
                    : notice)}
          </span>
          {activeDocUnbound && (
            <button
              type="button"
              onClick={() => void activateWorkspaceDoc()}
              style={{
                border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
                background: "transparent",
                color: "inherit",
                borderRadius: 6,
                padding: "2px 8px",
                cursor: "pointer",
                flexShrink: 0,
              }}
            >
              {t("office.backToWorkspaceDoc", "切回工作区文档")}
            </button>
          )}
          {externalChange && !activeDocUnbound && (
            <>
              <button
                type="button"
                onClick={() => void reload()}
                style={{
                  border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
                  background: "transparent",
                  color: "inherit",
                  borderRadius: 6,
                  padding: "2px 8px",
                  cursor: "pointer",
                  flexShrink: 0,
                }}
              >
                {t("office.reloadNow", "重新加载")}
              </button>
              <button
                type="button"
                onClick={keepLocalEdits}
                title={t(
                  "office.keepLocalHint",
                  "继续编辑当前内容；保存时若文件已被再次修改会重新提示",
                )}
                style={{
                  border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
                  background: "transparent",
                  color: "inherit",
                  borderRadius: 6,
                  padding: "2px 8px",
                  cursor: "pointer",
                  flexShrink: 0,
                }}
              >
                {t("office.keepLocal", "保留我的修改")}
              </button>
            </>
          )}
        </div>
      )}
      {wcAvailable === false ? (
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
      ) : bootReady ? (
        <iframe
          ref={iframeRef}
          title="WordCraft"
          src={iframeSrc}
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
      ) : (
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
      )}
    </div>
  );
}
