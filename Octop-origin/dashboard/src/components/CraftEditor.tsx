/**
 * CraftEditor — embeds a bundled ArtCraft web app (DeckCraft / GridCraft /
 * PdfCraft — WASM) inside a same-origin iframe and bridges its files to a
 * qingshan workspace file, mirroring WordCraftEditor.
 *
 * Shared craft-web-host protocol (?host=parent, see each app's HOSTING.md):
 *   iframe -> parent: <app>:ready    { version, appVersion }
 *   parent -> iframe: <app>:open     { name, bytes }
 *   iframe -> parent: <app>:save     { name, saveAs?, bytes }
 *   iframe -> parent: <app>:dirty    { dirty }
 *   iframe -> parent: <app>:failed   { error }
 *
 * The workspace file stays the single source of truth: saves go through
 * PUT /agents/{id}/workspace/binary (optional expected_sha256 guard), and a
 * 1.5s stat poll reloads the editor when the chat AI tools or another window
 * change the file.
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
import { scheduleWordcraftTask } from "../utils/wordcraftScheduler";
import {
  CRAFT_FETCH_HINTS,
  CRAFT_LABELS,
  applyCraftSetup,
  applyCraftTheme,
  checkCraftAvailable,
  prepareCraftStorage,
  seedDeckCraftFont,
  type CraftApp,
} from "../utils/craftApps";
import { installCraftUiTweaks } from "../utils/craftUiTweaks";

type BoundCraft = Exclude<CraftApp, "wordcraft">;

export interface CraftEditorProps {
  craft: BoundCraft;
  agentId: string;
  /** Workspace file path (workspace-relative, leading '/', or host-absolute). */
  path: string;
  /** Name signed on comments / notes inside the app. */
  author?: string;
  className?: string;
  style?: CSSProperties;
}

interface CraftSaveMessage {
  type: string;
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
  return rel.split("/").filter(Boolean).pop() || "document";
}

function safeFileName(name: string): string {
  return name.replace(/[\\/]/g, "_").trim();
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

export default function CraftEditor({
  craft,
  agentId,
  path,
  author,
  className,
  style,
}: CraftEditorProps) {
  const { t } = useTranslation();
  const { isDark } = useTheme();
  const appLabel = CRAFT_LABELS[craft];
  const initialRel = useMemo(
    () => toWorkspaceRel(path, agentId),
    [path, agentId],
  );
  const [currentRel, setCurrentRel] = useState(initialRel);
  const relRef = useRef(initialRel);

  const iframeRef = useRef<HTMLIFrameElement>(null);
  const iframeReadyRef = useRef(false);
  const canOpenRef = useRef(false);
  const fontSeededRef = useRef(false);
  const pendingBytesRef = useRef<ArrayBuffer | null>(null);
  const currentHashRef = useRef("");
  const dirtyRef = useRef(false);
  const savingRef = useRef(false);
  const loadingRef = useRef(false);

  const [status, setStatus] = useState<"loading" | "ready" | "error">(
    "loading",
  );
  const [available, setAvailable] = useState<boolean | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedTick, setSavedTick] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [externalChange, setExternalChange] = useState(false);
  const externalShaRef = useRef("");
  const dismissedExternalShaRef = useRef("");
  const isDarkRef = useRef(isDark);
  isDarkRef.current = isDark;
  const tweaksCleanupRef = useRef<(() => void) | null>(null);

  const iframeSrc = useMemo(() => {
    const params = new URLSearchParams({ host: "parent" });
    if (author) params.set("author", author);
    const base = `${publicUrl(`${craft}/`)}?${params.toString()}`;
    // PdfCraft only installs window.pdfcraft when `?control` is present; the
    // host uses it to mirror the app's light/dark display theme.
    return craft === "pdfcraft" ? `${base}&control` : base;
  }, [author, craft]);

  // Push the host's resolved light/dark mode (system when preference is
  // "system") into the embedded app. PdfCraft installs its control API just
  // after posting ready, so retry briefly until it is available.
  const applyThemeWithRetry = useCallback(
    (attempt = 0) => {
      const ok = applyCraftTheme(
        iframeRef.current?.contentWindow,
        craft,
        isDarkRef.current,
      );
      if (ok || attempt >= 25) return;
      window.setTimeout(() => applyThemeWithRetry(attempt + 1), 150);
    },
    [craft],
  );

  useEffect(() => {
    if (iframeReadyRef.current) applyThemeWithRetry();
  }, [isDark, applyThemeWithRetry]);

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

  const postOpen = useCallback(
    (bytes: ArrayBuffer, name: string) => {
      const win = iframeRef.current?.contentWindow;
      if (!win) return;
      win.postMessage(
        { type: `${craft}:open`, name, bytes },
        window.location.origin,
      );
    },
    [craft],
  );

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
        if (canOpenRef.current) {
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

  const keepLocalEdits = useCallback(() => {
    dismissedExternalShaRef.current = externalShaRef.current;
    setExternalChange(false);
  }, []);

  const handleSave = useCallback(
    async (data: CraftSaveMessage) => {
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
      const incomingName = safeFileName(data.name || "") || sourceBase;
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
        } else {
          // Save As (or export to a sibling file): write next to the original.
          // Apps without an explicit `saveAs` field (GridCraft) are treated as
          // Save As when the extension stays the same (an export to .pdf/.csv
          // stays a sibling copy).
          const extOf = (value: string) => {
            const dot = value.lastIndexOf(".");
            return dot >= 0 ? value.slice(dot).toLowerCase() : "";
          };
          const switchBound =
            data.saveAs === true ||
            (data.saveAs === undefined &&
              extOf(incomingName) === extOf(sourceBase));
          if (switchBound) {
            currentHashRef.current = newHash;
            relRef.current = targetRel;
            setCurrentRel(targetRel);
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

  const handleSaveRef = useRef(handleSave);
  handleSaveRef.current = handleSave;

  const attachHostSave = useCallback(() => {
    try {
      const win = iframeRef.current?.contentWindow as
        | (Window & { __octopCraftSave?: unknown })
        | null;
      if (win) {
        win.__octopCraftSave = (data: unknown) =>
          handleSaveRef.current(data as CraftSaveMessage);
      }
    } catch {
      /* iframe not ready */
    }
  }, []);

  const installTweaks = useCallback(() => {
    const el = iframeRef.current;
    if (!el) return;
    tweaksCleanupRef.current?.();
    tweaksCleanupRef.current = null;
    attachHostSave();
    try {
      tweaksCleanupRef.current = installCraftUiTweaks(el, craft, () =>
        isDarkRef.current,
      );
    } catch {
      /* iframe document not ready */
    }
  }, [attachHostSave, craft]);

  useEffect(() => {
    return () => {
      tweaksCleanupRef.current?.();
      tweaksCleanupRef.current = null;
    };
  }, []);

  // Bind the open workspace document as chat context (office_document).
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

  // Expose the editor's current selection so chat turns carry office_selection
  // (the WordCraftEditor does the same via window.<app> control APIs).
  const readSelection = useCallback(
    async (): Promise<WordCraftSelection | null> => {
      const win = iframeRef.current?.contentWindow;
      if (!win) return null;
      const api = (
        win as unknown as Record<
          string,
          {
            docInspect?: (params: Record<string, unknown>) => Promise<unknown>;
            execute?: (
              command: string,
              params?: Record<string, unknown>,
            ) => Promise<unknown>;
          } | undefined
        >
      )[craft];
      const race = <T,>(p: Promise<T>, ms: number): Promise<T | null> =>
        Promise.race([
          p.catch(() => null),
          new Promise<null>((resolve) =>
            window.setTimeout(() => resolve(null), ms),
          ),
        ]);

      // PdfCraft's web control channel does not answer (upstream issue), and
      // it draws its own selection on canvas — fall back to the browser
      // selection over the canvas text layer when present.
      if (craft === "pdfcraft") {
        try {
          const text = win.getSelection()?.toString().trim() || "";
          return text ? { text } : null;
        } catch {
          return null;
        }
      }
      if (!api?.docInspect || !api.execute) return null;
      try {
        const doc = (await race(api.docInspect({}), 1500)) as {
          selection?: {
            shapes?: number[];
            slide?: number;
            slides?: number[];
            text?: unknown;
          };
          activeSheet?: unknown;
          sheets?: Array<{ name?: unknown }>;
        } | null;
        const sel = doc?.selection;
        if (!doc || !sel) return null;

        // Text caret selection (editing a shape's text).
        if (typeof sel.text === "string" && sel.text.trim()) {
          return { text: sel.text.trim() };
        }

        if (craft === "gridcraft") {
          // GridCraft's docInspect.selection is a plain range string
          // ("A1:B2" or multi-area "A1:B2,D4").
          const range = String(doc.selection || "").trim();
          if (!range) return null;
          const sheetIndex = typeof doc.activeSheet === "number" ? doc.activeSheet : 0;
          const sheetName = String(doc.sheets?.[sheetIndex]?.name ?? "");
          const lines: string[] = [`选中区域 ${range}`];
          if (sheetName) lines[0] += `（工作表「${sheetName}」）`;
          const stats = (await race(
            api.execute("selection.stats", {}),
            1200,
          )) as { count?: number; numeric?: number; sum?: number } | null;
          if (stats && typeof stats.count === "number") {
            const parts = [`共 ${stats.count} 个单元格`];
            if (stats.numeric) {
              parts.push(`${stats.numeric} 个数值`);
              if (typeof stats.sum === "number") {
                parts.push(`合计 ${stats.sum}`);
              }
            }
            lines[0] += `：${parts.join("，")}`;
          }
          const read = (await race(
            api.execute("sheet.read", { range: range.split(",")[0] }),
            1500,
          )) as { values?: unknown[][] } | null;
          const values = read?.values ?? [];
          const capRows = 30;
          const capCols = 12;
          const shown = values.slice(0, capRows);
          for (const row of shown) {
            const cells = (row ?? [])
              .slice(0, capCols)
              .map((cell) =>
                cell === null || cell === undefined ? "" : String(cell),
              );
            if (cells.some((cell) => cell !== "")) {
              lines.push(cells.join(" | "));
            }
          }
          if (values.length > capRows) {
            lines.push(`（仅显示前 ${capRows} 行）`);
          }
          return { text: lines.join("\n") };
        }

        // DeckCraft: selected shape ids on a slide, or selected slides.
        if (craft === "deckcraft") {
          const slideIndex = typeof sel.slide === "number" ? sel.slide : 0;
          const docSlides = (await race(
            api.execute("document.inspect", {}),
            1500,
          )) as {
            slides?: Array<{ index?: number; title?: string }>;
          } | null;
          const titleOf = (index: number) =>
            docSlides?.slides?.find((s) => s.index === index)?.title || "";

          if (Array.isArray(sel.shapes) && sel.shapes.length > 0) {
            const slideInfo = (await race(
              api.execute("slide.inspect", { index: slideIndex }),
              1500,
            )) as {
              shapes?: Array<{
                id?: number;
                name?: string;
                kind?: string;
                text?: string;
              }>;
            } | null;
            const lines: string[] = [`已选中第 ${slideIndex + 1} 页的 ${sel.shapes.length} 个元素：`];
            for (const id of sel.shapes.slice(0, 10)) {
              const shape = slideInfo?.shapes?.find((sh) => sh.id === id);
              if (!shape) {
                lines.push(`- 元素 #${id}`);
                continue;
              }
              const label = shape.name || shape.kind || `#${id}`;
              const text = String(shape.text || "").trim();
              lines.push(
                `- ${label}${text ? `：「${text.slice(0, 200)}」` : "（无文本）"}`,
              );
            }
            const slideTitle = titleOf(slideIndex);
            if (slideTitle) lines.push(`（所在页标题：${slideTitle}）`);
            return { text: lines.join("\n") };
          }

          if (Array.isArray(sel.slides) && sel.slides.length > 0) {
            const lines = [`已选中 ${sel.slides.length} 张幻灯片：`];
            for (const index of sel.slides.slice(0, 10)) {
              const title = titleOf(index);
              lines.push(`- 第 ${index + 1} 页${title ? `：${title}` : ""}`);
            }
            return { text: lines.join("\n") };
          }
          return null;
        }
        return null;
      } catch {
        return null;
      }
    },
    [craft],
  );

  useEffect(() => {
    if (!agentId || !currentRel) return;
    setActiveWordCraftSelectionReader(agentId, readSelection);
    return () => clearActiveWordCraftSelectionReader(agentId, readSelection);
  }, [agentId, currentRel, readSelection]);

  // Probe the server for the static build before mounting the iframe.
  useEffect(() => {
    let alive = true;
    prepareCraftStorage(craft, isDarkRef.current);
    void checkCraftAvailable(craft).then((ok) => {
      if (!alive) return;
      setAvailable(ok);
    });
    return () => {
      alive = false;
    };
  }, [craft]);

  const retryAvailable = useCallback(() => {
    setAvailable(null);
    void checkCraftAvailable(craft, true).then((ok) => setAvailable(ok));
  }, [craft]);

  // Reset state and load the file whenever the bound file changes.
  useEffect(() => {
    relRef.current = initialRel;
    setCurrentRel(initialRel);
    pendingBytesRef.current = null;
    currentHashRef.current = "";
    dirtyRef.current = false;
    setDirty(false);
    setExternalChange(false);
    setNotice(null);
    setError(null);
    setSavedTick(0);
    setStatus("loading");
    if (available) void loadFile();
  }, [initialRel, loadFile, available]);

  // craft-web-host postMessage bridge.
  useEffect(() => {
    if (!available) return;
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.source !== iframeRef.current?.contentWindow) return;
      const data = event.data as { type?: string; [key: string]: unknown } | null;
      if (!data || typeof data.type !== "string") return;
      switch (data.type) {
        case `${craft}:ready`: {
          iframeReadyRef.current = true;
          void (async () => {
            installTweaks();
            if (craft === "deckcraft" && !fontSeededRef.current) {
              fontSeededRef.current = true;
              await seedDeckCraftFont(iframeRef.current?.contentWindow);
            }
            await applyCraftSetup(iframeRef.current?.contentWindow, craft);
            applyThemeWithRetry();
            canOpenRef.current = true;
            if (pendingBytesRef.current) {
              postOpen(pendingBytesRef.current, basename(relRef.current));
              setStatus("ready");
            } else {
              void loadFile();
            }
          })();
          break;
        }
        case `${craft}:dirty`:
          dirtyRef.current = !!data.dirty;
          setDirty(!!data.dirty);
          break;
        case `${craft}:failed`:
          setStatus("error");
          setError(String(data.error ?? `${appLabel} failed to start`));
          break;
        case `${craft}:save`:
          void handleSaveRef.current(data as unknown as CraftSaveMessage);
          break;
        default:
          break;
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [
    appLabel,
    applyThemeWithRetry,
    available,
    craft,
    installTweaks,
    loadFile,
    postOpen,
  ]);

  // Poll the workspace file; reload automatically when clean, prompt when dirty.
  useEffect(() => {
    if (!available) return;
    const runPoll = () => {
      if (loadingRef.current || savingRef.current) return;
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
            externalShaRef.current = info.sha256;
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
          if (canOpenRef.current) {
            postOpen(bytes, basename(rel));
          }
          setExternalChange(false);
          setNotice(
            t("office.aiReloaded", "检测到文件更新（AI/外部修改），已自动刷新"),
          );
        } catch {
          /* transient poll errors are ignored */
        }
      })();
    };
    return scheduleWordcraftTask({
      key: `craft-editor-stat-${craft}`,
      everyMs: 1500,
      skipHidden: true,
      fn: runPoll,
    });
  }, [agentId, available, craft, fetchFile, postOpen, t]);

  const frameStyle: CSSProperties = {
    flex: 1,
    width: "100%",
    minHeight: 0,
    border: 0,
    display: "block",
    background: "#e6e6e6",
  };

  return (
    <div
      className={className}
      data-craft={craft}
      data-craft-status={status}
      data-craft-saved={savedTick}
      data-craft-dirty={dirty}
      data-craft-saving={saving}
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
          <span
            style={{
              minWidth: 0,
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            {error ??
              (externalChange
                ? t(
                    "office.externalChanged",
                    "文件已被 AI 或其他窗口修改；当前有未保存的修改，重新加载会丢弃它们。",
                  )
                : notice)}
          </span>
          {externalChange && (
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
      {available === false ? (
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
            onClick={retryAvailable}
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
      ) : available ? (
        <iframe
          ref={iframeRef}
          title={appLabel}
          src={iframeSrc}
          onLoad={installTweaks}
          style={frameStyle}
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
