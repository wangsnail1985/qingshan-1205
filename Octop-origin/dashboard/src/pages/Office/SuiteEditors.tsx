/**
 * Suite editors — DeckCraft (.pptx) / GridCraft (.xlsx) / PdfCraft (.pdf)
 * pages for the 文档 hub, following the WordCraft pattern:
 *
 *   workspace file ⇄ inspect/save HTTP endpoints ⇄ in-place editor UI,
 *   with the floating chat (FloatingChat) docked bottom-right so AI edits
 *   (deck_edit_pptx / grid_edit_xlsx / pdf_edit_pdf) and manual edits
 *   converge on the same workspace file, backed by sha256 conflict
 *   detection and .office-history snapshots.
 *
 * Entry flow matches WordCraft: clicking a hub icon opens a file picker
 * (list existing workspace files / create a blank document) instead of
 * requiring an already-selected file.
 *
 * Editor scope:
 *  - DeckCraft: slide canvas with positioned shapes (click to select, edit
 *    text / geometry), add text boxes, add / duplicate / delete / reorder
 *    slides, speaker notes.
 *  - GridCraft: spreadsheet grid with formula bar, keyboard navigation,
 *    styles (bold / italic / alignment / fill), row / column / sheet ops.
 *  - PdfCraft: native preview + page selection, delete / rotate / reorder,
 *    merge workspace PDFs, find-and-replace text in the text layer.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { useAgent } from "../../context/AgentContext";
import {
  createSuiteDocument,
  inspectSuiteDocument,
  listSuiteDocuments,
  saveSuiteDocument,
  type SuiteCellStyle,
  type SuiteFileEntry,
  type SuiteInspect,
  type SuiteShape,
} from "../../api/modules/officeDoc";
import {
  setActiveWordCraftDoc,
  clearActiveWordCraftDoc,
} from "../../utils/activeWordCraftDoc";
import FloatingChat from "./FloatingChat";
import { getAuthToken, requestBlob } from "../../api/request";
import { withFromWorkspace } from "../../utils/fromWorkspace";

const POLL_MS = 2500;

type SuiteKind = "deck" | "grid" | "pdf";

const SUITE_META: Record<
  SuiteKind,
  {
    route: string;
    appName: string;
    appDesc: string;
    ext: string;
    defaultName: string;
  }
> = {
  deck: {
    route: "/office/deck",
    appName: "DeckCraft",
    appDesc: "AI 驱动的演示文稿编辑（.pptx）",
    ext: ".pptx",
    defaultName: "未命名演示文稿",
  },
  grid: {
    route: "/office/grid",
    appName: "GridCraft",
    appDesc: "AI 驱动的电子表格编辑（.xlsx）",
    ext: ".xlsx",
    defaultName: "未命名工作簿",
  },
  pdf: {
    route: "/office/pdf",
    appName: "PdfCraft",
    appDesc: "AI 驱动的 PDF 页面编辑（.pdf）",
    ext: ".pdf",
    defaultName: "未命名文档",
  },
};

function basename(rel: string): string {
  return rel.split("/").filter(Boolean).pop() || "document";
}

function withExt(name: string, ext: string): string {
  const trimmed = name.trim();
  if (!trimmed) return "";
  return trimmed.toLowerCase().endsWith(ext) ? trimmed : `${trimmed}${ext}`;
}

function formatBytes(size?: number): string {
  if (size === undefined || size === null) return "";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function colLabel(index: number): string {
  let n = index + 1;
  let label = "";
  while (n > 0) {
    const rem = (n - 1) % 26;
    label = String.fromCharCode(65 + rem) + label;
    n = Math.floor((n - 1) / 26);
  }
  return label;
}

// ------------------------------------------------------------ shared context

interface SuiteContextValue {
  agentId: string;
  filePath: string;
  go: (agentId: string, path: string | null) => void;
}

function useSuiteContext(kind: SuiteKind): SuiteContextValue {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim() || activeAgentId || "";
  const filePath = (params.get("file") || "").trim();
  const route = SUITE_META[kind].route;
  const go = useCallback(
    (nextAgent: string, nextPath: string | null) => {
      if (nextPath) {
        navigate(
          `${route}?agent=${encodeURIComponent(nextAgent)}&file=${encodeURIComponent(nextPath)}`,
        );
      } else {
        navigate(
          nextAgent ? `${route}?agent=${encodeURIComponent(nextAgent)}` : route,
        );
      }
    },
    [navigate, route],
  );
  return { agentId, filePath, go };
}

// -------------------------------------------------------------- data binding

function useSuiteDocument(agentId: string, path: string) {
  const [inspect, setInspect] = useState<SuiteInspect | null>(null);
  const [status, setStatus] = useState<
    "idle" | "loading" | "ready" | "error"
  >("idle");
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [savedTick, setSavedTick] = useState(0);
  const shaRef = useRef("");
  const inspectRef = useRef<SuiteInspect | null>(null);
  inspectRef.current = inspect;

  const load = useCallback(
    async (silent = false) => {
      if (!agentId || !path) return;
      if (!silent) setStatus("loading");
      try {
        const info = await inspectSuiteDocument(agentId, path);
        shaRef.current = info.sha256;
        setInspect(info);
        setConflict(false);
        setStatus("ready");
        setError(null);
      } catch (err) {
        setStatus("error");
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [agentId, path],
  );

  // Initial load + stat polling: banner + reload prompt when the file changes
  // underneath us (AI edit in chat or another browser window).
  useEffect(() => {
    if (!agentId || !path) {
      setInspect(null);
      setStatus("idle");
      setError(null);
      shaRef.current = "";
      return;
    }
    void load();
    let stopped = false;
    const timer = window.setInterval(() => {
      if (stopped || document.hidden || !shaRef.current) return;
      void (async () => {
        try {
          const token = getAuthToken();
          const response = await fetch(
            `/api/agents/${agentId}/workspace/stat?path=${encodeURIComponent(
              path.startsWith("/") ? path : `/${path}`,
            )}&from_workspace=true`,
            { headers: token ? { Authorization: `Bearer ${token}` } : {} },
          );
          if (!response.ok) return;
          const info = (await response.json()) as {
            exists?: boolean;
            sha256?: string;
          };
          if (!info.exists || !info.sha256) return;
          if (info.sha256 === shaRef.current) return;
          setConflict(true);
        } catch {
          /* transient */
        }
      })();
    }, POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [agentId, path, load]);

  // Bind chat context (same store WordCraftEditor uses) so chat turns carry
  // office_document for these file kinds too.
  useEffect(() => {
    if (!agentId || !path) return;
    const fullPath = path.startsWith("/") ? path : `/${path}`;
    setActiveWordCraftDoc({ agentId, path: fullPath, name: basename(path) });
    return () => clearActiveWordCraftDoc(agentId, fullPath);
  }, [agentId, path]);

  const save = useCallback(
    async (ops: Array<Record<string, unknown>>) => {
      if (!agentId || !path) {
        return { ok: false as const, error: "missing agent/path" };
      }
      try {
        const result = await saveSuiteDocument(
          agentId,
          path,
          ops,
          shaRef.current,
        );
        shaRef.current = result.sha256;
        setConflict(false);
        setError(null);
        await load(true);
        setSavedTick((n) => n + 1);
        return { ok: true as const, applied: result.applied };
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        if (/409|已被/.test(message)) setConflict(true);
        setError(message);
        return { ok: false as const, error: message };
      }
    },
    [agentId, path, load],
  );

  return {
    inspect,
    status,
    error,
    conflict,
    savedTick,
    load,
    save,
    setConflict,
  };
}

function BannerBar({
  conflict,
  savedTick,
  status,
  onReload,
  onKeep,
}: {
  conflict: boolean;
  savedTick: number;
  status: string;
  onReload: () => void;
  onKeep: () => void;
}) {
  const { t } = useTranslation();
  const [savedVisible, setSavedVisible] = useState(false);
  useEffect(() => {
    if (!savedTick) return;
    setSavedVisible(true);
    const timer = window.setTimeout(() => setSavedVisible(false), 2000);
    return () => window.clearTimeout(timer);
  }, [savedTick]);
  if (!conflict && !savedVisible) return null;
  const text = conflict
    ? t("office.suiteConflict", "文件已被 AI 或其他窗口修改，请重新加载后再编辑。")
    : status;
  return (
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
        color: conflict ? "#ad6800" : "inherit",
        background: conflict
          ? "rgba(250,173,20,0.16)"
          : "rgba(82,196,26,0.12)",
      }}
    >
      <span
        style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}
      >
        {text}
      </span>
      {conflict && (
        <>
          <button type="button" onClick={onReload} className="suite-banner-btn">
            {t("office.reloadNow", "重新加载")}
          </button>
          <button type="button" onClick={onKeep} className="suite-banner-btn">
            {t("office.keepLocal", "忽略提示")}
          </button>
        </>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- picker UI

function SuitePicker({
  kind,
  ctx,
}: {
  kind: SuiteKind;
  ctx: SuiteContextValue;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const meta = SUITE_META[kind];
  const { agentId, go } = ctx;
  const [files, setFiles] = useState<SuiteFileEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [creating, setCreating] = useState(false);

  const refresh = useCallback(async () => {
    if (!agentId) {
      setFiles([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const result = await listSuiteDocuments(agentId, kind);
      setFiles(result.files ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [agentId, kind]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleCreate = async () => {
    if (!agentId || creating) return;
    const filename = withExt(newName || meta.defaultName, meta.ext);
    setCreating(true);
    setError(null);
    try {
      const created = await createSuiteDocument(agentId, `/${filename}`);
      go(agentId, created.path);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="suite-editor">
      <div className="suite-header">
        <div className="suite-header-left">
          <button
            type="button"
            className="suite-btn"
            onClick={() => navigate("/office")}
          >
            ← {t("office.backToHub", "文档中心")}
          </button>
          <span className="suite-app-badge">{meta.appName.slice(0, 1)}</span>
          <span className="suite-file-name">{meta.appName}</span>
          <span className="suite-hint">{meta.appDesc}</span>
        </div>
        <div className="suite-header-actions">
          <button
            type="button"
            className="suite-btn"
            onClick={() => void refresh()}
            disabled={!agentId || loading}
          >
            {t("common.refresh", "刷新")}
          </button>
        </div>
      </div>
      <div className="suite-picker">
        {!agentId ? (
          <div className="suite-empty">
            {t("office.needExpert", "请先在左侧或顶部选择专家，再打开或新建文档。")}
          </div>
        ) : (
          <>
            <div className="suite-picker-row">
              <input
                className="suite-input"
                style={{ maxWidth: 360 }}
                placeholder={`${t("office.newFilePlaceholder", "新文件名，如")} ${meta.defaultName}`}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleCreate();
                }}
              />
              <button
                type="button"
                className="suite-btn suite-btn-primary"
                onClick={() => void handleCreate()}
                disabled={creating}
              >
                {creating
                  ? t("workspace.saving", "创建中…")
                  : `+ ${t("office.newFile", "新建文档")}${meta.ext}`}
              </button>
            </div>
            {error && <div className="suite-error-text">{error}</div>}
            <div className="suite-field-label" style={{ marginTop: 6 }}>
              {t("office.workspaceFiles", "工作区文件")}
            </div>
            {loading ? (
              <div className="suite-hint">
                {t("office.loading", "加载中…")}
              </div>
            ) : files.length === 0 ? (
              <div className="suite-empty">
                {t(
                  "office.noSuiteFiles",
                  "工作区里还没有这类文件，输入文件名新建一个，或让悬浮聊天中的 AI 生成。",
                )}
              </div>
            ) : (
              <div className="suite-picker-list">
                {files.map((file) => (
                  <button
                    key={file.path}
                    type="button"
                    className="suite-file-btn"
                    onClick={() => go(agentId, file.path)}
                  >
                    <span className="suite-file-name">{file.name}</span>
                    <span className="suite-file-meta">
                      {file.path}
                      {file.size !== undefined
                        ? ` · ${formatBytes(file.size)}`
                        : ""}
                      {file.modified_at
                        ? ` · ${new Date(file.modified_at).toLocaleString()}`
                        : ""}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}

// -------------------------------------------------------------- shared chrome

function SuiteHeader({
  kind,
  filePath,
  onOpen,
  children,
}: {
  kind: SuiteKind;
  filePath: string;
  onOpen: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation();
  const meta = SUITE_META[kind];
  return (
    <div className="suite-header">
      <div className="suite-header-left">
        <span className="suite-app-badge">{meta.appName.slice(0, 1)}</span>
        <span className="suite-file-name" title={filePath}>
          {basename(filePath)}
        </span>
        <span className="suite-hint">{meta.appName}</span>
      </div>
      <div className="suite-header-actions">
        {children}
        <button type="button" className="suite-btn" onClick={onOpen}>
          {t("office.openOther", "打开 / 新建")}
        </button>
      </div>
    </div>
  );
}

function EditorError({
  status,
  error,
  onOpen,
}: {
  status: string;
  error: string | null;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  if (status === "loading" || status === "idle") {
    return (
      <div className="suite-empty">{t("office.loading", "加载中…")}</div>
    );
  }
  if (status === "error") {
    return (
      <div className="suite-empty">
        <div className="suite-error-text" style={{ marginBottom: 8 }}>
          {error || t("office.loadFailed", "加载失败")}
        </div>
        <button type="button" className="suite-btn" onClick={onOpen}>
          {t("office.openOther", "打开 / 新建")}
        </button>
      </div>
    );
  }
  return null;
}

// ------------------------------------------------------------ DeckCraft

interface ShapeDraft {
  text?: string;
  left?: number;
  top?: number;
  width?: number;
  height?: number;
}

function shapeKindLabel(kind: string, t: (key: string, def: string) => string) {
  switch (kind) {
    case "title":
      return t("office.shapeTitle", "标题");
    case "body":
      return t("office.shapeBody", "正文占位符");
    case "text":
      return t("office.shapeText", "文本框");
    case "picture":
      return t("office.shapePicture", "图片");
    case "table":
      return t("office.shapeTable", "表格");
    case "chart":
      return t("office.shapeChart", "图表");
    default:
      return t("office.shapeOther", "图形");
  }
}

export function DeckPage() {
  const ctx = useSuiteContext("deck");
  if (!ctx.filePath) return <SuitePicker kind="deck" ctx={ctx} />;
  return (
    <DeckEditor
      agentId={ctx.agentId}
      filePath={ctx.filePath}
      go={ctx.go}
    />
  );
}

function DeckEditor({
  agentId,
  filePath,
  go,
}: {
  agentId: string;
  filePath: string;
  go: SuiteContextValue["go"];
}) {
  const { t } = useTranslation();
  const doc = useSuiteDocument(agentId, filePath);
  const deck = doc.inspect?.kind === "deck" ? doc.inspect : null;
  const [current, setCurrent] = useState(1);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [drafts, setDrafts] = useState<Record<string, ShapeDraft>>({});
  const [notesDraft, setNotesDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    setCurrent(1);
    setSelectedId(null);
    setDrafts({});
    setNotesDraft(null);
    setActionError(null);
  }, [agentId, filePath]);

  useEffect(() => {
    setDrafts({});
    setNotesDraft(null);
    setSelectedId(null);
  }, [doc.inspect?.sha256]);

  useEffect(() => {
    if (deck && current > deck.count) {
      setCurrent(Math.max(1, deck.count));
    }
  }, [deck, current]);

  const slide = useMemo(
    () => deck?.slides.find((s) => s.slide === current) ?? deck?.slides[0] ?? null,
    [deck, current],
  );
  const slideNo = slide?.slide ?? 1;
  const selectedShape =
    slide?.shapes.find((s) => s.id === selectedId) ?? null;

  const draftOf = (shape: SuiteShape): ShapeDraft =>
    drafts[`${slideNo}:${shape.id}`] ?? {};
  const textOf = (shape: SuiteShape): string =>
    draftOf(shape).text ?? shape.text;
  const geomOf = (shape: SuiteShape) => {
    const draft = draftOf(shape);
    return {
      left: draft.left ?? shape.left,
      top: draft.top ?? shape.top,
      width: draft.width ?? shape.width,
      height: draft.height ?? shape.height,
    };
  };

  const setDraft = (shapeId: number, patch: Partial<ShapeDraft>) => {
    setDrafts((prev) => {
      const key = `${slideNo}:${shapeId}`;
      return { ...prev, [key]: { ...(prev[key] ?? {}), ...patch } };
    });
  };

  const pendingCount =
    Object.values(drafts).filter((draft) => Object.keys(draft).length > 0)
      .length + (notesDraft !== null && slide && notesDraft !== slide.notes ? 1 : 0);

  const applyOps = async (
    ops: Array<Record<string, unknown>>,
  ): Promise<boolean> => {
    setSaving(true);
    setActionError(null);
    const result = await doc.save(ops);
    setSaving(false);
    if (!result.ok) {
      setActionError(result.error ?? t("office.saveFailed", "保存失败"));
      return false;
    }
    return true;
  };

  const handleSave = async () => {
    if (!deck || !slide) return;
    const ops: Array<Record<string, unknown>> = [];
    for (const [key, draft] of Object.entries(drafts)) {
      const [slidePart, idPart] = key.split(":");
      const targetSlide = Number(slidePart);
      const shapeId = Number(idPart);
      const shapes = deck.slides.find((s) => s.slide === targetSlide)?.shapes;
      const shape = shapes?.find((s) => s.id === shapeId);
      if (!shape) continue;
      const op: Record<string, unknown> = {
        op: "update_shape",
        slide: targetSlide,
        shape_id: shapeId,
      };
      let changed = false;
      if (draft.text !== undefined && draft.text !== shape.text) {
        op.text = draft.text;
        changed = true;
      }
      for (const geomKey of ["left", "top", "width", "height"] as const) {
        const value = draft[geomKey];
        if (
          value !== undefined &&
          Math.round(value) !== Math.round(shape[geomKey])
        ) {
          op[geomKey] = Math.round(value);
          changed = true;
        }
      }
      if (changed) ops.push(op);
    }
    if (notesDraft !== null && notesDraft !== slide.notes) {
      ops.push({ op: "set_notes", slide: slide.slide, text: notesDraft });
    }
    if (ops.length === 0) return;
    await applyOps(ops);
  };

  const handleAddSlide = async () => {
    if (!deck) return;
    const ok = await applyOps([
      {
        op: "add_slide",
        title: t("office.newSlideTitle", "新幻灯片"),
        body: [],
      },
    ]);
    if (ok) setCurrent(deck.count + 1);
  };

  const handleDuplicateSlide = async () => {
    if (!slide) return;
    const ok = await applyOps([
      { op: "duplicate_slide", slide: slide.slide },
    ]);
    if (ok) setCurrent(slide.slide + 1);
  };

  const handleDeleteSlide = async () => {
    if (!deck || !slide || deck.count <= 1) return;
    const ok = await applyOps([{ op: "delete_slide", slide: slide.slide }]);
    if (ok) setCurrent(Math.max(1, slide.slide - 1));
  };

  const handleMoveSlide = async (delta: number) => {
    if (!deck || !slide) return;
    const target = slide.slide + delta;
    if (target < 1 || target > deck.count) return;
    const ok = await applyOps([
      { op: "move_slide", slide: slide.slide, to: target },
    ]);
    if (ok) setCurrent(target);
  };

  const handleAddTextbox = async () => {
    if (!deck || !slide) return;
    await applyOps([
      {
        op: "add_textbox",
        slide: slide.slide,
        text: t("office.newTextbox", "新文本框"),
        left: Math.round(deck.width * 0.2),
        top: Math.round(deck.height * 0.4),
        width: Math.round(deck.width * 0.6),
        height: Math.round(deck.height * 0.14),
        font_size: 24,
      },
    ]);
  };

  const handleDeleteShape = async () => {
    if (!slide || !selectedShape) return;
    const ok = await applyOps([
      { op: "delete_shape", slide: slide.slide, shape_id: selectedShape.id },
    ]);
    if (ok) setSelectedId(null);
  };

  if (!deck) {
    return (
      <div className="suite-editor">
        <SuiteHeader
          kind="deck"
          filePath={filePath}
          onOpen={() => go(agentId, null)}
        />
        <EditorError
          status={doc.status}
          error={doc.error}
          onOpen={() => go(agentId, null)}
        />
        {agentId ? <FloatingChat agentId={agentId} /> : null}
      </div>
    );
  }

  return (
    <div className="suite-editor">
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load()}
        onKeep={() => doc.setConflict(false)}
      />
      <SuiteHeader
        kind="deck"
        filePath={filePath}
        onOpen={() => go(agentId, null)}
      >
        <span className="suite-hint">
          {pendingCount > 0
            ? t("office.pendingChanges", "{{count}} 项待保存", {
                count: pendingCount,
              })
            : t("office.slideCount", "{{count}} 页", { count: deck.count })}
        </span>
        <button
          type="button"
          className="suite-btn suite-btn-primary"
          onClick={() => void handleSave()}
          disabled={saving || pendingCount === 0}
        >
          {saving
            ? t("workspace.saving", "保存中…")
            : t("common.save", "保存")}
        </button>
      </SuiteHeader>
      {actionError && (
        <div className="suite-error-text" style={{ padding: "4px 16px" }}>
          {actionError}
        </div>
      )}
      <div className="suite-deck-layout">
        <div className="suite-deck-slides">
          {deck.slides.map((s) => (
            <button
              key={s.slide}
              type="button"
              className={`suite-slide-btn${s.slide === slideNo ? " selected" : ""}`}
              onClick={() => {
                setCurrent(s.slide);
                setSelectedId(null);
              }}
            >
              <span className="suite-slide-no">{s.slide}</span>
              <span className="suite-slide-title">
                {s.title || s.body[0] || t("office.blankSlide", "空白页")}
              </span>
            </button>
          ))}
          <button
            type="button"
            className="suite-slide-btn"
            onClick={() => void handleAddSlide()}
            disabled={saving}
          >
            + {t("office.addSlide", "新增幻灯片")}
          </button>
          <div className="suite-toolbar-group" style={{ marginTop: 8 }}>
            <button
              type="button"
              className="suite-btn"
              onClick={() => void handleMoveSlide(-1)}
              disabled={saving || slideNo <= 1}
            >
              ↑ {t("office.moveUp", "上移")}
            </button>
            <button
              type="button"
              className="suite-btn"
              onClick={() => void handleMoveSlide(1)}
              disabled={saving || slideNo >= deck.count}
            >
              ↓ {t("office.moveDown", "下移")}
            </button>
          </div>
          <div className="suite-toolbar-group">
            <button
              type="button"
              className="suite-btn"
              onClick={() => void handleDuplicateSlide()}
              disabled={saving}
            >
              {t("office.duplicateSlide", "复制本页")}
            </button>
            <button
              type="button"
              className="suite-btn"
              onClick={() => void handleDeleteSlide()}
              disabled={saving || deck.count <= 1}
            >
              {t("office.deleteSlide", "删除本页")}
            </button>
          </div>
          <button
            type="button"
            className="suite-btn"
            onClick={() => void handleAddTextbox()}
            disabled={saving || !slide}
          >
            + {t("office.addTextbox", "添加文本框")}
          </button>
        </div>

        <div className="suite-deck-main">
          <div className="suite-deck-canvas-wrap">
            {slide ? (
              <div
                className="suite-deck-canvas"
                style={{ aspectRatio: `${deck.width} / ${deck.height}` }}
              >
                {slide.shapes.map((shape) => {
                  if (shape.width <= 0 || shape.height <= 0) return null;
                  const geom = geomOf(shape);
                  const selected = shape.id === selectedId;
                  return (
                    <div
                      key={shape.id}
                      className={`suite-deck-shape${selected ? " selected" : ""}${
                        shape.has_text ? " text" : ""
                      }`}
                      style={{
                        left: `${(geom.left / deck.width) * 100}%`,
                        top: `${(geom.top / deck.height) * 100}%`,
                        width: `${(geom.width / deck.width) * 100}%`,
                        height: `${(geom.height / deck.height) * 100}%`,
                        fontWeight: shape.kind === "title" ? 700 : 400,
                      }}
                      onClick={() => setSelectedId(shape.id)}
                      title={`${shape.name || shape.kind}`}
                    >
                      {shape.has_text ? (
                        <span className="suite-deck-shape-text">
                          {textOf(shape)}
                        </span>
                      ) : (
                        <span className="suite-deck-shape-kind">
                          {shapeKindLabel(shape.kind, t)}
                        </span>
                      )}
                    </div>
                  );
                })}
                {slide.shapes.length === 0 && (
                  <div className="suite-deck-blank">
                    {t("office.blankSlideHint", "空白幻灯片，点击左侧“添加文本框”开始")}
                  </div>
                )}
              </div>
            ) : null}
          </div>
          {slide ? (
            <div className="suite-deck-notes">
              <span className="suite-field-label">
                {t("office.slideNotes", "演讲者备注")}
              </span>
              <textarea
                className="suite-input"
                rows={3}
                value={notesDraft ?? slide.notes}
                onChange={(e) => setNotesDraft(e.target.value)}
              />
            </div>
          ) : null}
        </div>

        <div className="suite-deck-side">
          {selectedShape ? (
            <div className="suite-panel">
              <div className="suite-panel-title">
                {selectedShape.name || shapeKindLabel(selectedShape.kind, t)}
                <button
                  type="button"
                  className="suite-link-btn"
                  onClick={() => setSelectedId(null)}
                >
                  {t("common.close", "关闭")}
                </button>
              </div>
              {selectedShape.has_text ? (
                <label>
                  <span className="suite-field-label">
                    {t("office.shapeText", "文本")}
                  </span>
                  <textarea
                    className="suite-input"
                    rows={5}
                    value={textOf(selectedShape)}
                    onChange={(e) =>
                      setDraft(selectedShape.id, { text: e.target.value })
                    }
                  />
                </label>
              ) : null}
              <div className="suite-geom-grid">
                {(
                  [
                    ["left", "X%"],
                    ["top", "Y%"],
                    ["width", "W%"],
                    ["height", "H%"],
                  ] as const
                ).map(([key, label]) => {
                  const divisor =
                    key === "left" || key === "width"
                      ? deck.width
                      : deck.height;
                  const geom = geomOf(selectedShape);
                  return (
                    <label key={key}>
                      <span className="suite-field-label">{label}</span>
                      <input
                        className="suite-input"
                        type="number"
                        step={1}
                        value={Math.round((geom[key] / divisor) * 1000) / 10}
                        onChange={(e) => {
                          const pct = Number(e.target.value);
                          if (!Number.isFinite(pct)) return;
                          setDraft(selectedShape.id, {
                            [key]: Math.round((pct / 100) * divisor),
                          });
                        }}
                      />
                    </label>
                  );
                })}
              </div>
              <button
                type="button"
                className="suite-btn"
                onClick={() => void handleDeleteShape()}
                disabled={saving}
              >
                {t("office.deleteShape", "删除此元素")}
              </button>
            </div>
          ) : (
            <div className="suite-hint" style={{ padding: 8 }}>
              {t(
                "office.shapeHint",
                "点击画布中的元素选中并编辑文本、位置和尺寸；也可以从下方列表选择。",
              )}
            </div>
          )}
          {slide ? (
            <div className="suite-panel">
              <div className="suite-panel-title">
                {t("office.shapeList", "本页元素")}
              </div>
              <div className="suite-shape-list">
                {slide.shapes.map((shape, index) => (
                  <button
                    key={shape.id}
                    type="button"
                    className={`suite-shape-item${
                      shape.id === selectedId ? " selected" : ""
                    }`}
                    onClick={() => setSelectedId(shape.id)}
                  >
                    <span className="suite-shape-kind">
                      {shapeKindLabel(shape.kind, t)}
                    </span>
                    <span className="suite-shape-text">
                      {textOf(shape) || `#${index + 1} ${shape.name}`}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}

// ------------------------------------------------------------ GridCraft

const GRID_FILLS: Array<{ value: string; label: string }> = [
  { value: "", label: "无" },
  { value: "FFF2CC", label: "黄" },
  { value: "E2EFDA", label: "绿" },
  { value: "DDEBF7", label: "蓝" },
  { value: "FCE4E4", label: "红" },
];

export function GridPage() {
  const ctx = useSuiteContext("grid");
  if (!ctx.filePath) return <SuitePicker kind="grid" ctx={ctx} />;
  return (
    <GridEditor
      agentId={ctx.agentId}
      filePath={ctx.filePath}
      go={ctx.go}
    />
  );
}

function GridEditor({
  agentId,
  filePath,
  go,
}: {
  agentId: string;
  filePath: string;
  go: SuiteContextValue["go"];
}) {
  const { t } = useTranslation();
  const doc = useSuiteDocument(agentId, filePath);
  const grid = doc.inspect?.kind === "grid" ? doc.inspect : null;
  const [sheetName, setSheetName] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [styleEdits, setStyleEdits] = useState<Record<string, SuiteCellStyle>>(
    {},
  );
  const [selected, setSelected] = useState({ r: 0, c: 0 });
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const inputRefs = useRef<Record<string, HTMLInputElement | null>>({});

  useEffect(() => {
    setSheetName(null);
    setEdits({});
    setStyleEdits({});
    setSelected({ r: 0, c: 0 });
    setActionError(null);
  }, [agentId, filePath]);

  useEffect(() => {
    setEdits({});
    setStyleEdits({});
    setSelected({ r: 0, c: 0 });
  }, [doc.inspect?.sha256]);

  const sheet = useMemo(() => {
    if (!grid) return null;
    return (
      grid.sheets.find((s) => s.name === (sheetName ?? grid.active)) ??
      grid.sheets[0] ??
      null
    );
  }, [grid, sheetName]);

  const rowCount = sheet
    ? Math.max(
        20,
        Math.min(200, Math.max(sheet.rows.length + 5, sheet.maxRow + 3)),
      )
    : 0;
  const colCount = sheet
    ? Math.max(
        10,
        Math.min(
          40,
          Math.max((sheet.rows[0]?.length ?? 0) + 3, sheet.maxCol + 2),
        ),
      )
    : 0;

  const selectionAddress = `${colLabel(selected.c)}${selected.r + 1}`;

  const styleAt = useCallback(
    (address: string): SuiteCellStyle => ({
      ...(sheet?.styles?.[address] ?? {}),
      ...(styleEdits[address] ?? {}),
    }),
    [sheet, styleEdits],
  );

  const originalValue = (r: number, c: number): string => {
    const raw = sheet?.rows[r]?.[c];
    return raw === null || raw === undefined ? "" : String(raw);
  };

  const valueAt = (r: number, c: number): string => {
    const address = `${colLabel(c)}${r + 1}`;
    return address in edits ? edits[address] : originalValue(r, c);
  };

  const focusCell = (r: number, c: number) => {
    const rr = Math.max(0, Math.min(rowCount - 1, r));
    const cc = Math.max(0, Math.min(colCount - 1, c));
    setSelected({ r: rr, c: cc });
    const address = `${colLabel(cc)}${rr + 1}`;
    window.requestAnimationFrame(() => {
      inputRefs.current[address]?.focus();
      inputRefs.current[address]?.select();
    });
  };

  const updateCell = (address: string, value: string, original: string) => {
    setEdits((prev) => {
      const next = { ...prev };
      if (value === original) delete next[address];
      else next[address] = value;
      return next;
    });
  };

  const setStyle = (address: string, patch: Partial<SuiteCellStyle>) => {
    setStyleEdits((prev) => ({
      ...prev,
      [address]: { ...(prev[address] ?? {}), ...patch },
    }));
  };

  const applyOps = async (
    ops: Array<Record<string, unknown>>,
  ): Promise<boolean> => {
    setSaving(true);
    setActionError(null);
    const result = await doc.save(ops);
    setSaving(false);
    if (!result.ok) {
      setActionError(result.error ?? t("office.saveFailed", "保存失败"));
      return false;
    }
    return true;
  };

  const pendingCount =
    Object.keys(edits).length + Object.keys(styleEdits).length;

  const handleSave = async () => {
    if (!sheet || pendingCount === 0) return;
    const ops: Array<Record<string, unknown>> = [];
    if (Object.keys(edits).length > 0) {
      ops.push({ op: "set_cells", sheet: sheet.name, cells: { ...edits } });
    }
    if (Object.keys(styleEdits).length > 0) {
      ops.push({
        op: "set_style",
        sheet: sheet.name,
        cells: { ...styleEdits },
      });
    }
    const ok = await applyOps(ops);
    if (ok) {
      setEdits({});
      setStyleEdits({});
    }
  };

  const switchSheet = (name: string) => {
    if (sheet && name === sheet.name) return;
    if (
      pendingCount > 0 &&
      !window.confirm(
        t(
          "office.discardPendingConfirm",
          "当前工作表有未保存的修改，切换后将丢弃，是否继续？",
        ),
      )
    ) {
      return;
    }
    setSheetName(name);
    setEdits({});
    setStyleEdits({});
    setSelected({ r: 0, c: 0 });
  };

  const handleAddSheet = async () => {
    const defaultName = `Sheet${(grid?.sheets.length ?? 0) + 1}`;
    const name = window.prompt(t("office.newSheetName", "新工作表名称"), defaultName);
    if (!name || !name.trim()) return;
    const ok = await applyOps([{ op: "add_sheet", name: name.trim() }]);
    if (ok) setSheetName(name.trim());
  };

  const handleRenameSheet = async () => {
    if (!sheet) return;
    const next = window.prompt(t("office.renameSheetPrompt", "工作表新名称"), sheet.name);
    if (!next || !next.trim() || next.trim() === sheet.name) return;
    const ok = await applyOps([
      { op: "rename_sheet", from: sheet.name, to: next.trim() },
    ]);
    if (ok) setSheetName(next.trim());
  };

  const handleDeleteSheet = async () => {
    if (!sheet || !grid) return;
    if (grid.sheets.length <= 1) return;
    if (
      !window.confirm(
        t("office.deleteSheetConfirm", "确定删除工作表 {{name}}？", {
          name: sheet.name,
        }),
      )
    ) {
      return;
    }
    const ok = await applyOps([{ op: "delete_sheet", name: sheet.name }]);
    if (ok) setSheetName(null);
  };

  if (!grid || !sheet) {
    return (
      <div className="suite-editor">
        <SuiteHeader
          kind="grid"
          filePath={filePath}
          onOpen={() => go(agentId, null)}
        />
        <EditorError
          status={doc.status}
          error={doc.error}
          onOpen={() => go(agentId, null)}
        />
        {agentId ? <FloatingChat agentId={agentId} /> : null}
      </div>
    );
  }

  const selectedStyle = styleAt(selectionAddress);

  return (
    <div className="suite-editor">
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load()}
        onKeep={() => doc.setConflict(false)}
      />
      <SuiteHeader
        kind="grid"
        filePath={filePath}
        onOpen={() => go(agentId, null)}
      >
        <span className="suite-hint">
          {pendingCount > 0
            ? t("office.pendingCells", "{{count}} 个单元格待保存", {
                count: pendingCount,
              })
            : t("office.gridHint", "直接点击单元格编辑；保存后写回工作区")}
        </span>
        <button
          type="button"
          className="suite-btn suite-btn-primary"
          onClick={() => void handleSave()}
          disabled={saving || pendingCount === 0}
        >
          {saving
            ? t("workspace.saving", "保存中…")
            : t("common.save", "保存")}
        </button>
      </SuiteHeader>
      {actionError && (
        <div className="suite-error-text" style={{ padding: "4px 16px" }}>
          {actionError}
        </div>
      )}
      <div className="suite-grid-toolbar">
        <div className="suite-toolbar-group">
          {grid.sheets.map((s) => (
            <button
              key={s.name}
              type="button"
              className={`suite-btn${s.name === sheet.name ? " suite-btn-active" : ""}`}
              onClick={() => switchSheet(s.name)}
            >
              {s.name}
            </button>
          ))}
          <button type="button" className="suite-btn" onClick={() => void handleAddSheet()} disabled={saving}>
            +
          </button>
        </div>
        <div className="suite-toolbar-group">
          <button
            type="button"
            className={`suite-btn${selectedStyle.bold ? " suite-btn-active" : ""}`}
            title={t("office.bold", "加粗")}
            onClick={() =>
              setStyle(selectionAddress, { bold: !selectedStyle.bold })
            }
          >
            <b>B</b>
          </button>
          <button
            type="button"
            className={`suite-btn${selectedStyle.italic ? " suite-btn-active" : ""}`}
            title={t("office.italic", "斜体")}
            onClick={() =>
              setStyle(selectionAddress, { italic: !selectedStyle.italic })
            }
          >
            <i>I</i>
          </button>
          <button
            type="button"
            className={`suite-btn${selectedStyle.align === "left" ? " suite-btn-active" : ""}`}
            title={t("office.alignLeft", "左对齐")}
            onClick={() => setStyle(selectionAddress, { align: "left" })}
          >
            ⇤
          </button>
          <button
            type="button"
            className={`suite-btn${selectedStyle.align === "center" ? " suite-btn-active" : ""}`}
            title={t("office.alignCenter", "居中")}
            onClick={() => setStyle(selectionAddress, { align: "center" })}
          >
            ↔
          </button>
          <button
            type="button"
            className={`suite-btn${selectedStyle.align === "right" ? " suite-btn-active" : ""}`}
            title={t("office.alignRight", "右对齐")}
            onClick={() => setStyle(selectionAddress, { align: "right" })}
          >
            ⇥
          </button>
          <select
            className="suite-input"
            style={{ width: 88, padding: "4px 6px" }}
            value={selectedStyle.fill ?? ""}
            onChange={(e) =>
              setStyle(selectionAddress, { fill: e.target.value })
            }
            aria-label={t("office.fillColor", "填充颜色")}
          >
            {GRID_FILLS.map((fill) => (
              <option key={fill.value} value={fill.value}>
                {t("office.fill", "填充")}:{fill.label}
              </option>
            ))}
          </select>
        </div>
        <div className="suite-toolbar-group">
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              void applyOps([{ op: "add_row", sheet: sheet.name, values: [] }])
            }
            disabled={saving}
          >
            + {t("office.addRow", "追加行")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              void applyOps([{ op: "insert_row", sheet: sheet.name, index: selected.r + 1 }])
            }
            disabled={saving}
          >
            + {t("office.insertRow", "插入行")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              void applyOps([{ op: "delete_row", sheet: sheet.name, index: selected.r + 1 }])
            }
            disabled={saving}
          >
            − {t("office.deleteRow", "删除行")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              void applyOps([{ op: "add_col", sheet: sheet.name }])
            }
            disabled={saving}
          >
            + {t("office.addCol", "追加列")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              void applyOps([
                { op: "delete_col", sheet: sheet.name, index: selected.c + 1 },
              ])
            }
            disabled={saving}
          >
            − {t("office.deleteCol", "删除列")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() => void handleRenameSheet()}
            disabled={saving}
          >
            {t("office.renameSheet", "重命名表")}
          </button>
          <button
            type="button"
            className="suite-btn"
            onClick={() => void handleDeleteSheet()}
            disabled={saving || grid.sheets.length <= 1}
          >
            {t("office.deleteSheet", "删除表")}
          </button>
        </div>
      </div>
      <div className="suite-formula-bar">
        <span className="suite-formula-cell">{selectionAddress}</span>
        <span className="suite-formula-fx">fx</span>
        <input
          className="suite-input"
          value={valueAt(selected.r, selected.c)}
          onChange={(e) =>
            updateCell(
              selectionAddress,
              e.target.value,
              originalValue(selected.r, selected.c),
            )
          }
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              focusCell(selected.r + 1, selected.c);
            }
          }}
          aria-label={t("office.formulaBar", "公式栏")}
        />
      </div>
      <div className="suite-grid-wrap">
        <table className="suite-grid">
          <thead>
            <tr>
              <th />
              {Array.from({ length: colCount }).map((_, c) => (
                <th key={c} className={c === selected.c ? "suite-grid-active" : ""}>
                  {colLabel(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: rowCount }).map((_, r) => (
              <tr key={r}>
                <th className={r === selected.r ? "suite-grid-active" : ""}>
                  {r + 1}
                </th>
                {Array.from({ length: colCount }).map((_, c) => {
                  const address = `${colLabel(c)}${r + 1}`;
                  const original = originalValue(r, c);
                  const value = valueAt(r, c);
                  const changed = address in edits;
                  const style = styleAt(address);
                  const isSelected = r === selected.r && c === selected.c;
                  return (
                    <td key={c} className={isSelected ? "suite-grid-selected" : ""}>
                      <input
                        ref={(el) => {
                          inputRefs.current[address] = el;
                        }}
                        value={value}
                        data-changed={changed ? "1" : "0"}
                        style={{
                          fontWeight: style.bold ? 700 : 400,
                          fontStyle: style.italic ? "italic" : "normal",
                          textAlign: style.align ?? "left",
                          background: style.fill ? `#${style.fill}` : undefined,
                          color: style.color ? `#${style.color}` : undefined,
                        }}
                        onFocus={() => setSelected({ r, c })}
                        onChange={(e) => updateCell(address, e.target.value, original)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            focusCell(r + 1, c);
                          } else if (e.key === "Tab") {
                            e.preventDefault();
                            focusCell(r, c + (e.shiftKey ? -1 : 1));
                          }
                        }}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {(sheet.maxRow > 200 || sheet.maxCol > 40) && (
          <div className="suite-hint" style={{ padding: "8px 4px" }}>
            {t(
              "office.gridTruncated",
              "仅显示前 {{rows}} 行 × {{cols}} 列（共 {{totalRows}} 行）。更多内容请让 AI 处理。",
              {
                rows: 200,
                cols: 40,
                totalRows: sheet.maxRow,
              },
            )}
          </div>
        )}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}

// ------------------------------------------------------------ PdfCraft

export function PdfPage() {
  const ctx = useSuiteContext("pdf");
  if (!ctx.filePath) return <SuitePicker kind="pdf" ctx={ctx} />;
  return (
    <PdfEditor
      agentId={ctx.agentId}
      filePath={ctx.filePath}
      go={ctx.go}
    />
  );
}

function PdfEditor({
  agentId,
  filePath,
  go,
}: {
  agentId: string;
  filePath: string;
  go: SuiteContextValue["go"];
}) {
  const { t } = useTranslation();
  const doc = useSuiteDocument(agentId, filePath);
  const pdf = doc.inspect?.kind === "pdf" ? doc.inspect : null;
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [selectedPages, setSelectedPages] = useState<number[]>([]);
  const [rotateDeg, setRotateDeg] = useState("90");
  const [findText, setFindText] = useState("");
  const [replaceText, setReplaceText] = useState("");
  const [mergePath, setMergePath] = useState("");
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const urlRef = useRef<string | null>(null);

  useEffect(() => {
    setSelectedPages([]);
    setActionError(null);
    setFindText("");
    setReplaceText("");
    setMergePath("");
  }, [agentId, filePath]);

  useEffect(() => {
    setSelectedPages([]);
  }, [doc.inspect?.sha256]);

  // Native preview via authenticated blob (iframe can't set headers).
  useEffect(() => {
    if (!agentId || !filePath || doc.status !== "ready") return;
    let revoked = false;
    void (async () => {
      try {
        const blob = await requestBlob(
          withFromWorkspace(
            `/agents/${agentId}/workspace/download?path=${encodeURIComponent(
              filePath.startsWith("/") ? filePath : `/${filePath}`,
            )}`,
          ),
        );
        const url = URL.createObjectURL(blob);
        if (revoked) {
          URL.revokeObjectURL(url);
          return;
        }
        if (urlRef.current) URL.revokeObjectURL(urlRef.current);
        urlRef.current = url;
        setPreviewUrl(url);
      } catch {
        /* preview failure is non-fatal */
      }
    })();
    return () => {
      revoked = true;
    };
  }, [agentId, filePath, doc.savedTick, doc.status]);

  useEffect(() => {
    return () => {
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
    };
  }, []);

  const runOps = async (
    ops: Array<Record<string, unknown>>,
  ): Promise<boolean> => {
    setSaving(true);
    setActionError(null);
    const result = await doc.save(ops);
    setSaving(false);
    if (!result.ok) {
      setActionError(result.error ?? t("office.saveFailed", "保存失败"));
      return false;
    }
    setSelectedPages([]);
    return true;
  };

  const togglePage = (page: number) => {
    setSelectedPages((prev) =>
      prev.includes(page)
        ? prev.filter((p) => p !== page)
        : [...prev, page].sort((a, b) => a - b),
    );
  };

  if (!pdf) {
    return (
      <div className="suite-editor">
        <SuiteHeader
          kind="pdf"
          filePath={filePath}
          onOpen={() => go(agentId, null)}
        />
        <EditorError
          status={doc.status}
          error={doc.error}
          onOpen={() => go(agentId, null)}
        />
        {agentId ? <FloatingChat agentId={agentId} /> : null}
      </div>
    );
  }

  const rotationOf = (page: number): number =>
    pdf.pageDetails?.find((detail) => detail.page === page)?.rotation ?? 0;

  return (
    <div className="suite-editor">
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load()}
        onKeep={() => doc.setConflict(false)}
      />
      <SuiteHeader
        kind="pdf"
        filePath={filePath}
        onOpen={() => go(agentId, null)}
      >
        <span className="suite-hint">
          {t("office.pdfPages", "{{pages}} 页", { pages: pdf.pages })}
          {selectedPages.length > 0
            ? ` · ${t("office.pagesSelected", "已选 {{count}} 页", {
                count: selectedPages.length,
              })}`
            : ""}
        </span>
      </SuiteHeader>
      {actionError && (
        <div className="suite-error-text" style={{ padding: "4px 16px" }}>
          {actionError}
        </div>
      )}
      <div className="suite-grid-toolbar">
        <div className="suite-toolbar-group">
          <button
            type="button"
            className="suite-btn"
            onClick={() =>
              setSelectedPages(
                selectedPages.length === pdf.pages
                  ? []
                  : Array.from({ length: pdf.pages }, (_, i) => i + 1),
              )
            }
          >
            {selectedPages.length === pdf.pages
              ? t("office.clearSelection", "清空选择")
              : t("office.selectAllPages", "全选页")}
          </button>
          <select
            className="suite-input"
            style={{ width: 110, padding: "4px 6px" }}
            value={rotateDeg}
            onChange={(e) => setRotateDeg(e.target.value)}
            aria-label={t("office.rotateAngle", "旋转角度")}
          >
            <option value="90">{t("office.rotate90", "旋转 90°")}</option>
            <option value="180">{t("office.rotate180", "旋转 180°")}</option>
            <option value="270">{t("office.rotate270", "旋转 270°")}</option>
          </select>
          <button
            type="button"
            className="suite-btn"
            disabled={saving || selectedPages.length === 0}
            onClick={() =>
              void runOps([
                {
                  op: "rotate",
                  pages: selectedPages,
                  degrees: Number(rotateDeg),
                },
              ])
            }
          >
            {t("office.rotateSelected", "旋转所选")}
          </button>
          <button
            type="button"
            className="suite-btn"
            disabled={saving}
            onClick={() =>
              void runOps([
                { op: "rotate", pages: "all", degrees: Number(rotateDeg) },
              ])
            }
          >
            {t("office.rotateAll", "全部旋转")}
          </button>
          <button
            type="button"
            className="suite-btn"
            disabled={saving || selectedPages.length === 0}
            onClick={() =>
              void runOps([{ op: "delete_pages", pages: selectedPages }])
            }
          >
            {t("office.deletePages", "删除所选页")}
          </button>
          <button
            type="button"
            className="suite-btn"
            disabled={
              saving ||
              selectedPages.length === 0 ||
              selectedPages.length >= pdf.pages
            }
            onClick={() =>
              void runOps([
                { op: "keep_pages", pages: [...selectedPages].sort((a, b) => a - b) },
              ])
            }
          >
            {t("office.keepSelectedPages", "仅保留所选页")}
          </button>
        </div>
      </div>
      <div className="suite-grid-toolbar">
        <div className="suite-toolbar-group" style={{ flex: 1 }}>
          <input
            className="suite-input"
            style={{ width: 180 }}
            placeholder={t("office.findText", "查找文字")}
            value={findText}
            onChange={(e) => setFindText(e.target.value)}
          />
          <input
            className="suite-input"
            style={{ width: 180 }}
            placeholder={t("office.replaceWith", "替换为")}
            value={replaceText}
            onChange={(e) => setReplaceText(e.target.value)}
          />
          <button
            type="button"
            className="suite-btn"
            disabled={saving || !findText.trim()}
            onClick={() =>
              void runOps([
                {
                  op: "replace_text",
                  find: findText,
                  replace: replaceText,
                  pages: selectedPages.length > 0 ? selectedPages : "all",
                },
              ])
            }
          >
            {selectedPages.length > 0
              ? t("office.replaceSelected", "替换所选页")
              : t("office.replaceAll", "全部替换")}
          </button>
          <span className="suite-hint">
            {t(
              "office.replaceHint",
              "仅替换可选中的文本层；替换后请检查字号和版式",
            )}
          </span>
        </div>
      </div>
      <div className="suite-grid-toolbar">
        <div className="suite-toolbar-group" style={{ flex: 1 }}>
          <input
            className="suite-input"
            style={{ width: 260 }}
            placeholder={t("office.mergePlaceholder", "合并工作区 PDF 路径，如 /b.pdf")}
            value={mergePath}
            onChange={(e) => setMergePath(e.target.value)}
          />
          <button
            type="button"
            className="suite-btn"
            disabled={saving || !mergePath.trim()}
            onClick={() =>
              void runOps([
                { op: "merge", path: mergePath.trim(), after: pdf.pages },
              ])
            }
          >
            {t("office.mergeEnd", "合并到末尾")}
          </button>
        </div>
      </div>
      <div className="suite-page-chips">
        {Array.from({ length: pdf.pages }, (_, index) => index + 1).map(
          (page) => {
            const active = selectedPages.includes(page);
            const rotation = rotationOf(page);
            return (
              <button
                key={page}
                type="button"
                className={`suite-page-chip${active ? " selected" : ""}`}
                onClick={() => togglePage(page)}
                title={t("office.togglePage", "点击选择第 {{page}} 页", {
                  page,
                })}
              >
                {page}
                {rotation ? <span className="suite-page-rot">↻{rotation}°</span> : null}
              </button>
            );
          },
        )}
      </div>
      <div className="suite-pdf-preview">
        {previewUrl ? (
          <iframe
            title="PDF 预览"
            src={previewUrl}
            style={{ width: "100%", height: "100%", border: 0 }}
          />
        ) : (
          <div className="suite-empty">{t("office.loading", "加载中…")}</div>
        )}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}
