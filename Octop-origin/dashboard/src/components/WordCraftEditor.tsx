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
import { ensureWordCraftBootstrap } from "../utils/wordcraftBootstrap";
import { installWordCraftUiTweaks } from "../utils/wordcraftUiTweaks";

interface WordCraftDocInspectResult {
  selection?: {
    text?: string;
    anchor?: unknown;
    focus?: unknown;
  };
}

interface WordCraftPageApi {
  docInspect?: (
    params: Record<string, unknown>,
  ) => Promise<WordCraftDocInspectResult>;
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
    const ok = await loadFile({ silent: true });
    if (ok) setNotice(t("office.reloaded", "已重新加载"));
  }, [loadFile, t]);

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
  useEffect(() => {
    if (!agentId || !currentRel) return;
    const docPath = `/${currentRel}`;
    setActiveWordCraftDoc({
      agentId,
      path: docPath,
      name: basename(currentRel),
    });
    return () => clearActiveWordCraftDoc(agentId, docPath);
  }, [agentId, currentRel]);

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
    if (!agentId) return;
    setActiveWordCraftSelectionReader(agentId, readSelection);
    return () => clearActiveWordCraftSelectionReader(agentId, readSelection);
  }, [agentId, readSelection]);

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
    void ensureWordCraftBootstrap().finally(() => {
      if (alive) setBootReady(true);
    });
    return () => {
      alive = false;
    };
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

  // Poll the workspace file; reload automatically when clean, prompt when dirty.
  useEffect(() => {
    let stopped = false;
    const timer = window.setInterval(() => {
      if (stopped || document.hidden || loadingRef.current || savingRef.current) {
        return;
      }
      if (!currentHashRef.current) return;
      void (async () => {
        try {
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
          if (dirtyRef.current) {
            setExternalChange(true);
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
    }, 2500);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [agentId, fetchFile, postOpen, t]);

  return (
    <div
      className={className}
      data-wc-status={status}
      data-wc-saved={savedTick}
      data-wc-dirty={dirty}
      data-wc-saving={saving}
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
      {(externalChange || error || notice) && (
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
            color: error ? "#cf1322" : externalChange ? "#ad6800" : "inherit",
            background: error
              ? "rgba(255,77,79,0.1)"
              : externalChange
                ? "rgba(250,173,20,0.16)"
                : "rgba(82,196,26,0.12)",
          }}
        >
          <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>
            {error ?? (externalChange
              ? t(
                  "office.externalChanged",
                  "文件已被 AI 或其他窗口修改；当前有未保存的修改，重新加载会丢弃它们。",
                )
              : notice)}
          </span>
          {externalChange && (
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
          )}
        </div>
      )}
      {bootReady ? (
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
