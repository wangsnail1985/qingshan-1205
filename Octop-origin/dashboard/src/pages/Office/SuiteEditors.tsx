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
 * MVP scope (visual-fidelity editors like Univer can replace these later):
 *  - DeckCraft: slide outline editor (title / body lines / notes per slide)
 *  - GridCraft: editable cell grid over the used range
 *  - PdfCraft: native PDF preview + page ops toolbar (delete / rotate / merge)
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";

import { useAgent } from "../../context/AgentContext";
import {
  inspectSuiteDocument,
  saveSuiteDocument,
  type SuiteInspect,
} from "../../api/modules/officeDoc";
import {
  setActiveWordCraftDoc,
  clearActiveWordCraftDoc,
} from "../../utils/activeWordCraftDoc";
import FloatingChat from "./FloatingChat";
import { getAuthToken, requestBlob } from "../../api/request";
import { withFromWorkspace } from "../../utils/fromWorkspace";

const POLL_MS = 2500;

function basename(rel: string): string {
  return rel.split("/").filter(Boolean).pop() || "document";
}

/** Shared scaffold: workspace binding, polling, conflict banner, chat dock. */
function useSuiteDocument(agentId: string | null, path: string) {
  const [inspect, setInspect] = useState<SuiteInspect | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [error, setError] = useState<string | null>(null);
  const [conflict, setConflict] = useState(false);
  const [externalChange, setExternalChange] = useState(false);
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
        setExternalChange(false);
        setStatus("ready");
        setError(null);
      } catch (err) {
        setStatus("error");
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [agentId, path],
  );

  // Bind chat context (same store WordCraftEditor uses) so chat turns carry
  // office_document for these file kinds too.
  useEffect(() => {
    if (!agentId || !path) return;
    setActiveWordCraftDoc({
      agentId,
      path: path.startsWith("/") ? path : `/${path}`,
      name: basename(path),
    });
    return () => clearActiveWordCraftDoc(agentId, path.startsWith("/") ? path : `/${path}`);
  }, [agentId, path]);

  // Initial load + stat polling: auto-reload when clean, conflict banner when dirty.
  useEffect(() => {
    void load();
    if (!agentId || !path) return;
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
          const info = (await response.json()) as { exists?: boolean; sha256?: string };
          if (!info.exists || !info.sha256) return;
          if (info.sha256 === shaRef.current) return;
          if (inspectRef.current && inspectRef.current.kind === "deck") {
            // deck edits are form-based; prompt via banner in both cases
          }
          setConflict(true);
          setExternalChange(true);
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

  const save = useCallback(
    async (ops: Array<Record<string, unknown>>) => {
      if (!agentId || !path) throw new Error("missing agent/path");
      try {
        const result = await saveSuiteDocument(agentId, path, ops, shaRef.current);
        shaRef.current = result.sha256;
        setSavedTick((n) => n + 1);
        setConflict(false);
        setExternalChange(false);
        setError(null);
        await load(true);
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
    externalChange,
    savedTick,
    load,
    save,
    setConflict,
    setExternalChange,
  };
}

function BannerBar({
  conflict,
  savedTick,
  onReload,
  onKeep,
  status,
}: {
  conflict: boolean;
  savedTick: number;
  onReload: () => void;
  onKeep: () => void;
  status: string;
}) {
  const { t } = useTranslation();
  const show = conflict || savedTick > 0;
  if (!show) return null;
  const text = conflict
    ? t("office.suiteConflict", "文件已被 AI 或其他窗口修改，请刷新后编辑。")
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
        background: conflict ? "rgba(250,173,20,0.16)" : "rgba(82,196,26,0.12)",
      }}
    >
      <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis" }}>{text}</span>
      {conflict && (
        <>
          <button type="button" onClick={onReload} className="suite-banner-btn">
            {t("office.reloadNow", "重新加载")}
          </button>
          <button type="button" onClick={onKeep} className="suite-banner-btn">
            {t("office.keepLocal", "保留我的修改")}
          </button>
        </>
      )}
    </div>
  );
}

const wrapStyle = {
  flex: 1,
  minHeight: 0,
  display: "flex",
  flexDirection: "column",
  background: "var(--fn-bg-layout, #f5f5f5)",
  position: "relative",
} as const;

const cardStyle = {
  flex: 1,
  minHeight: 0,
  margin: "12px 16px 16px",
  display: "flex",
  flexDirection: "column",
  background: "var(--fn-bg-container, #fff)",
  borderRadius: 8,
  padding: 16,
  overflow: "auto",
} as const;

const btnStyle = {
  border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
  background: "var(--fn-bg-container, #fff)",
  color: "var(--fn-text-primary, #111827)",
  borderRadius: 6,
  padding: "5px 12px",
  cursor: "pointer",
  fontSize: 12,
} as const;

// ------------------------------------------------------------ DeckCraft

export function DeckPage() {
  const [params] = useSearchParams();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim() || activeAgentId || "";
  const filePath = (params.get("file") || "").trim();
  const doc = useSuiteDocument(agentId, filePath);
  const { t } = useTranslation();
  const deck = doc.inspect?.kind === "deck" ? doc.inspect : null;
  const [current, setCurrent] = useState(1);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);

  const slide = deck?.slides.find((s) => s.slide === current) ?? deck?.slides[0] ?? null;

  useEffect(() => {
    if (slide) {
      setTitle(slide.title);
      setBody(slide.body.join("\n"));
      setNotes(slide.notes);
    }
  }, [slide?.slide, slide, doc?.savedTick]);

  const handleSaveSlide = async () => {
    if (!slide) return;
    setSaving(true);
    await doc.save([
      {
        op: "set_slide_text",
        slide: slide.slide,
        title,
        body: body.split("\n").filter((line) => line.trim()),
      },
      { op: "set_notes", slide: slide.slide, text: notes },
    ]);
    setSaving(false);
  };

  const handleAdd = async () => {
    if (!deck) return;
    setSaving(true);
    await doc.save([
      {
        op: "add_slide",
        title: t("office.newSlideTitle", "新幻灯片"),
        body: [],
      },
    ]);
    setCurrent(deck.count + 1);
    setSaving(false);
  };

  const handleDuplicate = async () => {
    if (!slide || !deck) return;
    setSaving(true);
    await doc.save([
      {
        op: "duplicate_slide",
        slide: slide.slide,
        title: `${slide.title} (${t("common.copy", "副本")})`,
        body: slide.body,
      },
    ]);
    setCurrent(slide.slide + 1);
    setSaving(false);
  };

  const handleDelete = async () => {
    if (!slide || !deck || deck.count <= 1) return;
    setSaving(true);
    await doc.save([{ op: "delete_slide", slide: slide.slide }]);
    setCurrent(Math.max(1, slide.slide - 1));
    setSaving(false);
  };

  return (
    <div style={wrapStyle}>
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load(true)}
        onKeep={() => {
          doc.setConflict(false);
          doc.setExternalChange(false);
        }}
      />
      <div style={cardStyle} data-testid="deck-editor">
        {doc.status === "loading" ? (
          <div style={{ color: "var(--fn-text-tertiary)", fontSize: 13 }}>{t("office.loading", "加载中…")}</div>
        ) : doc.status === "error" ? (
          <div style={{ color: "#cf1322", fontSize: 13 }}>{doc.error}</div>
        ) : deck ? (
          <>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
              {deck.slides.map((s) => (
                <button
                  key={s.slide}
                  type="button"
                  onClick={() => setCurrent(s.slide)}
                  style={{
                    ...btnStyle,
                    fontWeight: s.slide === current ? 700 : 400,
                    borderColor:
                      s.slide === current ? "var(--fn-color-primary, #2563eb)" : undefined,
                    color: s.slide === current ? "var(--fn-color-primary, #2563eb)" : undefined,
                  }}
                >
                  {s.slide}
                </button>
              ))}
              <span style={{ flex: 1 }} />
              <button type="button" style={btnStyle} onClick={() => void handleAdd()}>
                + {t("office.addSlide", "新增幻灯片")}
              </button>
              <button type="button" style={btnStyle} onClick={() => void handleDuplicate()}>
                {t("office.duplicateSlide", "复制本页")}
              </button>
              <button
                type="button"
                style={btnStyle}
                onClick={() => void handleDelete()}
                disabled={deck.count <= 1}
              >
                {t("office.deleteSlide", "删除本页")}
              </button>
            </div>
            {slide ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 860 }}>
                <label>
                  <span className="suite-field-label">{t("office.slideTitle", "标题")}</span>
                  <input
                    className="suite-input"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                  />
                </label>
                <label>
                  <span className="suite-field-label">
                    {t("office.slideBody", "正文（每行一个段落）")}
                  </span>
                  <textarea
                    className="suite-input"
                    rows={8}
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                  />
                </label>
                <label>
                  <span className="suite-field-label">{t("office.slideNotes", "演讲者备注")}</span>
                  <textarea
                    className="suite-input"
                    rows={3}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                  />
                </label>
                <div>
                  <button
                    type="button"
                    style={{ ...btnStyle, background: "var(--fn-color-primary, #2563eb)", color: "#fff" }}
                    onClick={() => void handleSaveSlide()}
                    disabled={saving}
                  >
                    {saving ? t("workspace.saving", "保存中…") : t("common.save", "保存本页")}
                  </button>
                </div>
              </div>
            ) : null}
          </>
        ) : null}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}

// ------------------------------------------------------------ GridCraft

export function GridPage() {
  const [params] = useSearchParams();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim() || activeAgentId || "";
  const filePath = (params.get("file") || "").trim();
  const doc = useSuiteDocument(agentId, filePath);
  const { t } = useTranslation();
  const grid = doc.inspect?.kind === "grid" ? doc.inspect : null;
  const [sheetName, setSheetName] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  const sheet = grid?.sheets.find((s) => s.name === (sheetName ?? grid.active)) ?? grid?.sheets[0] ?? null;

  useEffect(() => {
    setEdits({});
  }, [sheet?.name, doc?.savedTick]);

  const colLabel = (index: number): string => {
    let n = index + 1;
    let label = "";
    while (n > 0) {
      const rem = (n - 1) % 26;
      label = String.fromCharCode(65 + rem) + label;
      n = Math.floor((n - 1) / 26);
    }
    return label;
  };

  const handleSave = async () => {
    if (!sheet || Object.keys(edits).length === 0) return;
    setSaving(true);
    const result = await doc.save([{ op: "set_cells", sheet: sheet.name, cells: { ...edits } }]);
    if (result.ok) setEdits({});
    setSaving(false);
  };

  const handleAddRow = async () => {
    if (!sheet) return;
    setSaving(true);
    await doc.save([{ op: "add_row", sheet: sheet.name, values: [] }]);
    setSaving(false);
  };

  return (
    <div style={wrapStyle}>
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load(true)}
        onKeep={() => {
          doc.setConflict(false);
          doc.setExternalChange(false);
        }}
      />
      <div style={{ ...cardStyle, gap: 10 }} data-testid="grid-editor">
        {doc.status === "loading" ? (
          <div style={{ color: "var(--fn-text-tertiary)", fontSize: 13 }}>{t("office.loading", "加载中…")}</div>
        ) : doc.status === "error" ? (
          <div style={{ color: "#cf1322", fontSize: 13 }}>{doc.error}</div>
        ) : grid ? (
          <>
            <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              {grid.sheets.map((s) => (
                <button
                  key={s.name}
                  type="button"
                  onClick={() => setSheetName(s.name)}
                  style={{
                    ...btnStyle,
                    fontWeight: s.name === (sheetName ?? grid.active) ? 700 : 400,
                    borderColor:
                      s.name === (sheetName ?? grid.active)
                        ? "var(--fn-color-primary, #2563eb)"
                        : undefined,
                  }}
                >
                  {s.name}
                </button>
              ))}
              <span style={{ flex: 1 }} />
              <span className="suite-hint">
                {Object.keys(edits).length > 0
                  ? t("office.pendingCells", "{{count}} 个单元格待保存", {
                      count: Object.keys(edits).length,
                    })
                  : t("office.gridHint", "直接点击单元格编辑；保存后写回工作区")}
              </span>
              <button type="button" style={btnStyle} onClick={() => void handleAddRow()}>
                + {t("office.addRow", "追加行")}
              </button>
              <button
                type="button"
                style={{
                  ...btnStyle,
                  background: Object.keys(edits).length
                    ? "var(--fn-color-primary, #2563eb)"
                    : undefined,
                  color: Object.keys(edits).length ? "#fff" : undefined,
                }}
                onClick={() => void handleSave()}
                disabled={saving || Object.keys(edits).length === 0}
              >
                {saving ? t("workspace.saving", "保存中…") : t("common.save", "保存修改")}
              </button>
            </div>
            {sheet ? (
              <div style={{ flex: 1, minHeight: 0, overflow: "auto" }}>
                <table className="suite-grid">
                  <thead>
                    <tr>
                      <th />
                      {Array.from({ length: Math.max(sheet.rows[0]?.length ?? 0, sheet.maxCol > 60 ? 60 : sheet.maxCol) }).map(
                        (_, c) => (
                          <th key={c}>{colLabel(c)}</th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {sheet.rows.map((row, r) => (
                      <tr key={r}>
                        <th>{r + 1}</th>
                        {Array.from({
                          length: Math.max(row.length ?? 0, sheet.rows[0]?.length ?? 0),
                        }).map((_, c) => {
                          const address = `${colLabel(c)}${r + 1}`;
                          const value = edits[address] ?? String(row[c] ?? "");
                          const changed = address in edits;
                          return (
                            <td key={c}>
                              <input
                                value={value}
                                onChange={(e) =>
                                  setEdits((prev) => ({ ...prev, [address]: e.target.value }))
                                }
                                data-changed={changed ? "1" : "0"}
                              />
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {sheet.maxRow > sheet.rows.length && (
                  <div className="suite-hint" style={{ padding: "8px 4px" }}>
                    {t("office.gridTruncated", "仅显示前 {{shown}} 行（共 {{total}} 行），更多内容请在聊天中让 AI 处理", { shown: sheet.rows.length, total: sheet.maxRow })}
                  </div>
                )}
              </div>
            ) : null}
          </>
        ) : null}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}

// ------------------------------------------------------------ PdfCraft

export function PdfPage() {
  const [params] = useSearchParams();
  const { activeAgentId } = useAgent();
  const agentId = (params.get("agent") || "").trim() || activeAgentId || "";
  const filePath = (params.get("file") || "").trim();
  const doc = useSuiteDocument(agentId, filePath);
  const { t } = useTranslation();
  const pdf = doc.inspect?.kind === "pdf" ? doc.inspect : null;
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [pageInput, setPageInput] = useState("");
  const [mergePath, setMergePath] = useState("");
  const [saving, setSaving] = useState(false);
  const urlRef = useRef<string | null>(null);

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

  const runOps = async (ops: Array<Record<string, unknown>>) => {
    setSaving(true);
    await doc.save(ops);
    setSaving(false);
  };

  const parsePages = (raw: string): number[] =>
    Array.from(
      new Set(
        raw
          .split(/[,，\s]+/)
          .map((part) => parseInt(part, 10))
          .filter((n) => Number.isFinite(n) && n > 0),
      ),
    );

  return (
    <div style={wrapStyle}>
      <BannerBar
        conflict={doc.conflict}
        savedTick={doc.savedTick}
        status={t("office.suiteSaved", "已保存到工作区")}
        onReload={() => void doc.load(true)}
        onKeep={() => {
          doc.setConflict(false);
          doc.setExternalChange(false);
        }}
      />
      <div style={{ ...cardStyle, gap: 10 }} data-testid="pdf-editor">
        {doc.status === "loading" ? (
          <div style={{ color: "var(--fn-text-tertiary)", fontSize: 13 }}>{t("office.loading", "加载中…")}</div>
        ) : doc.status === "error" ? (
          <div style={{ color: "#cf1322", fontSize: 13 }}>{doc.error}</div>
        ) : pdf ? (
          <>
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span className="suite-hint">
                {t("office.pdfPages", "{{pages}} 页", { pages: pdf.pages })}
              </span>
              <input
                className="suite-input"
                style={{ width: 160 }}
                placeholder={t("office.deletePagesPlaceholder", "删除页码，如 2,5")}
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
              />
              <button
                type="button"
                style={btnStyle}
                disabled={saving || !pageInput.trim()}
                onClick={() => void runOps([{ op: "delete_pages", pages: parsePages(pageInput) }])}
              >
                {t("office.deletePages", "删除页")}
              </button>
              <select
                className="suite-input"
                style={{ width: 110 }}
                value="90"
                onChange={(e) =>
                  void runOps([
                    {
                      op: "rotate",
                      pages: "all",
                      degrees: Number(e.target.value),
                    },
                  ])
                }
                disabled={saving}
                aria-label={t("office.rotateAll", "全部页旋转")}
              >
                <option value="90">{t("office.rotate90", "全部旋转 90°")}</option>
                <option value="180">{t("office.rotate180", "全部旋转 180°")}</option>
                <option value="270">{t("office.rotate270", "全部旋转 270°")}</option>
              </select>
              <input
                className="suite-input"
                style={{ width: 200 }}
                placeholder={t("office.mergePlaceholder", "合并工作区 PDF 路径，如 /b.pdf")}
                value={mergePath}
                onChange={(e) => setMergePath(e.target.value)}
              />
              <button
                type="button"
                style={btnStyle}
                disabled={saving || !mergePath.trim()}
                onClick={() => void runOps([{ op: "merge", path: mergePath.trim(), after: pdf.pages }])}
              >
                {t("office.mergeEnd", "合并到末尾")}
              </button>
            </div>
            <div style={{ flex: 1, minHeight: 0, border: "1px solid var(--fn-border, rgba(0,0,0,0.1))", borderRadius: 8, overflow: "hidden" }}>
              {previewUrl ? (
                <iframe title="PDF 预览" src={previewUrl} style={{ width: "100%", height: "100%", border: 0 }} />
              ) : (
                <div style={{ padding: 24, color: "var(--fn-text-tertiary)", fontSize: 13 }}>
                  {t("office.loading", "加载中…")}
                </div>
              )}
            </div>
          </>
        ) : null}
      </div>
      {agentId ? <FloatingChat agentId={agentId} /> : null}
    </div>
  );
}
