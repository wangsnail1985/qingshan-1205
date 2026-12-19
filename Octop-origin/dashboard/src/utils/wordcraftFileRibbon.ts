/**
 * File-tab ribbon for the embedded WordCraft web app.
 *
 * WordCraft's native File tab opens a full-page, canvas-drawn Backstage with a
 * blue vertical menu. This module intercepts clicks on that tab and renders an
 * in-place ribbon instead (same structure as the Home tab: tab strip + groups
 * of large/small command buttons), wired to WordCraft's own commands.
 */

interface WordCraftUiInspect {
  ui?: {
    backstage?: boolean;
    author?: string;
    initials?: string;
    ribbon?: { tabs?: Array<{ name?: string; hidden?: boolean }> };
    editing?: {
      checkSpelling?: boolean;
      typingReplacesSelection?: boolean;
      marks?: Record<string, boolean>;
    };
  };
  dirty?: boolean;
  canvasRect?: number[];
}

interface WordCraftApi {
  execute?: (
    command: string,
    params?: Record<string, unknown>,
  ) => Promise<unknown>;
  uiInspect?: (params: Record<string, unknown>) => Promise<WordCraftUiInspect>;
}

import { scheduleWordcraftTask } from "./wordcraftScheduler";

const TAB_NAMES: Array<{ name: string; label: string }> = [
  { name: "File", label: "文件" },
  { name: "Home", label: "开始" },
  { name: "Insert", label: "插入" },
  { name: "Draw", label: "绘图" },
  { name: "Design", label: "设计" },
  { name: "Layout", label: "布局" },
  { name: "References", label: "引用" },
  { name: "Mailings", label: "邮件" },
  { name: "Review", label: "审阅" },
  { name: "View", label: "视图" },
];

const EXTRA_TAB_LABELS: Record<string, string> = {
  Developer: "开发工具",
  Citations: "引文",
  Help: "帮助",
  "Table Design": "表格设计",
  "Table Layout": "表格布局",
  Equation: "公式",
  "Picture Format": "图片格式",
  "Shape Format": "形状格式",
  "SmartArt Design": "SmartArt 设计",
  Outlining: "大纲",
  "Chart Design": "图表设计",
};

const ICONS: Record<string, string> = {
  new: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M9 15h6"/><path d="M12 12v6"/>',
  open: '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  recover: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
  save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
  saveAs: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2h-7"/><path d="M5 3h10"/><path d="M7 3v4a1 1 0 0 0 1 1h5"/><path d="M3 15h9"/><path d="m9 12 3 3-3 3"/><path d="M5 21h2"/>',
  print: '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 14h12v8H6z"/><path d="M6 9V3h12v6"/>',
  export: '<path d="M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M2 15h10"/><path d="m9 12 3 3-3 3"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  options: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  pdf: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M9 15h6"/><path d="M9 18h6"/>',
  image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
};

function iconSvg(name: string, size: number): string {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${
    ICONS[name] || ""
  }</svg>`;
}

const STYLE = `
[data-octop-wc-file-root] {
  position: fixed;
  inset: 0;
  z-index: 2147483100;
  pointer-events: none;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC",
    "Microsoft YaHei", sans-serif;
  font-size: 12px;
  line-height: 1.4;
}
[data-octop-wc-file-root][data-octop-wc-theme="light"] {
  --wc-tabbar: #f0f0f0;
  --wc-body: #f9f9f9;
  --wc-card: #ffffff;
  --wc-text: #1f1f1f;
  --wc-muted: #6b7280;
  --wc-border: #d9d9d9;
  --wc-hover: rgba(0, 0, 0, 0.06);
  --wc-active: rgba(0, 0, 0, 0.1);
  --wc-accent: #3b5bdb;
}
[data-octop-wc-file-root][data-octop-wc-theme="dark"] {
  --wc-tabbar: #1f1f1f;
  --wc-body: #2c2c2c;
  --wc-card: #242424;
  --wc-text: #ececec;
  --wc-muted: #a3a3a3;
  --wc-border: #474747;
  --wc-hover: rgba(255, 255, 255, 0.08);
  --wc-active: rgba(255, 255, 255, 0.14);
  --wc-accent: #8ea2ff;
}
[data-octop-wc-file-root] button {
  font-family: inherit;
}
[data-octop-wc-file-panel] {
  display: none;
  position: absolute;
  left: 0;
  right: 0;
  top: 30px;
  height: 128px;
  flex-direction: column;
  pointer-events: auto;
  background: var(--wc-body);
  color: var(--wc-text);
  box-sizing: border-box;
  box-shadow: inset 0 -1px 0 var(--wc-border);
}
[data-octop-wc-file-root][data-open="1"] [data-octop-wc-file-panel] {
  display: flex;
}
[data-octop-wc-file-tabbar] {
  height: 30px;
  flex: 0 0 30px;
  box-sizing: border-box;
  display: flex;
  align-items: stretch;
  gap: 1px;
  padding: 0 8px;
  background: var(--wc-tabbar);
  border-bottom: 1px solid var(--wc-border);
  overflow: hidden;
}
[data-octop-wc-file-tab] {
  position: relative;
  height: 100%;
  padding: 0 12px;
  border: 0;
  background: transparent;
  color: var(--wc-text);
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
  flex: 0 0 auto;
}
[data-octop-wc-file-tab]:hover {
  background: var(--wc-hover);
}
[data-octop-wc-file-tab][data-active="1"] {
  color: var(--wc-accent);
  font-weight: 600;
}
[data-octop-wc-file-tab][data-active="1"]::after {
  content: "";
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 0;
  height: 3px;
  border-radius: 2px 2px 0 0;
  background: var(--wc-accent);
}
[data-octop-wc-file-body] {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: stretch;
  padding: 5px 8px 2px;
  background: var(--wc-body);
  overflow: hidden;
  box-sizing: border-box;
}
[data-octop-wc-file-group] {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 0 10px;
  min-width: 0;
}
[data-octop-wc-file-group-content] {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  gap: 2px;
}
[data-octop-wc-file-group-stack] {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
}
[data-octop-wc-file-group-label] {
  flex: 0 0 15px;
  line-height: 15px;
  text-align: center;
  color: var(--wc-muted);
  font-size: 11px;
  white-space: nowrap;
}
[data-octop-wc-file-divider] {
  width: 1px;
  align-self: stretch;
  margin: 4px 0 17px;
  background: var(--wc-border);
  flex: 0 0 1px;
}
.o-wc-file-btn {
  display: inline-flex;
  align-items: center;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
  border-radius: 6px;
  white-space: nowrap;
  box-sizing: border-box;
}
.o-wc-file-btn:hover {
  background: var(--wc-hover);
}
.o-wc-file-btn:active {
  background: var(--wc-active);
}
.o-wc-file-btn:focus-visible {
  outline: 2px solid var(--wc-accent);
  outline-offset: -2px;
}
.o-wc-file-btn-large {
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  min-width: 58px;
  height: 62px;
  padding: 4px 8px;
  font-size: 12px;
}
.o-wc-file-btn-small {
  flex-direction: row;
  justify-content: flex-start;
  gap: 6px;
  height: 24px;
  padding: 0 8px;
  font-size: 12px;
}
.o-wc-file-toast {
  position: fixed;
  left: 50%;
  bottom: 44px;
  transform: translateX(-50%);
  z-index: 2147483300;
  max-width: min(520px, calc(100vw - 40px));
  padding: 8px 14px;
  border-radius: 8px;
  background: rgba(31, 31, 31, 0.92);
  color: #fff;
  font-size: 12px;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
  pointer-events: none;
  white-space: pre-wrap;
  word-break: break-word;
}
.o-wc-file-toast[data-kind="error"] {
  background: #b42318;
}
.o-wc-file-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2147483200;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.3);
  pointer-events: auto;
}
.o-wc-file-modal {
  width: min(440px, calc(100vw - 32px));
  max-height: min(560px, calc(100vh - 64px));
  display: flex;
  flex-direction: column;
  background: var(--wc-card);
  color: var(--wc-text);
  border: 1px solid var(--wc-border);
  border-radius: 12px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.34);
  overflow: hidden;
  font-size: 13px;
}
.o-wc-file-modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px 10px;
  font-size: 15px;
  font-weight: 600;
  border-bottom: 1px solid var(--wc-border);
}
.o-wc-file-modal-x {
  width: 26px;
  height: 26px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  font-size: 18px;
  line-height: 1;
}
.o-wc-file-modal-x:hover {
  background: var(--wc-hover);
}
.o-wc-file-modal-body {
  padding: 14px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.o-wc-file-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--wc-border);
}
.o-wc-file-btn-primary,
.o-wc-file-btn-secondary {
  height: 30px;
  padding: 0 12px;
  border-radius: 6px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  flex: 0 0 auto;
}
.o-wc-file-btn-primary {
  border: 1px solid var(--wc-accent);
  background: var(--wc-accent);
  color: #fff;
}
.o-wc-file-btn-secondary {
  border: 1px solid var(--wc-border);
  background: transparent;
  color: var(--wc-text);
}
.o-wc-file-btn-secondary:hover {
  background: var(--wc-hover);
}
.o-wc-file-info-grid {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 7px 12px;
  align-items: baseline;
}
.o-wc-file-info-key {
  color: var(--wc-muted);
  font-size: 12px;
}
.o-wc-file-info-value {
  min-width: 0;
  overflow-wrap: anywhere;
  font-size: 12px;
}
.o-wc-file-field-label {
  font-size: 12px;
  color: var(--wc-muted);
  margin-bottom: 4px;
  display: block;
}
.o-wc-file-input {
  width: 100%;
  height: 32px;
  box-sizing: border-box;
  border: 1px solid var(--wc-border);
  border-radius: 6px;
  padding: 0 9px;
  background: var(--wc-card);
  color: var(--wc-text);
  font: inherit;
  font-size: 13px;
  outline: none;
}
.o-wc-file-input:focus {
  border-color: var(--wc-accent);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--wc-accent) 22%, transparent);
}
.o-wc-file-hint {
  font-size: 12px;
  color: var(--wc-muted);
  line-height: 1.5;
}
.o-wc-file-error {
  font-size: 12px;
  color: #d4380d;
  line-height: 1.5;
}
.o-wc-file-check-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  cursor: pointer;
}
.o-wc-file-check-row input {
  accent-color: var(--wc-accent);
  width: 14px;
  height: 14px;
  margin: 0;
}
.o-wc-file-export-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.o-wc-file-export-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 10px;
  border: 1px solid var(--wc-border);
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.o-wc-file-export-item:hover {
  background: var(--wc-hover);
  border-color: var(--wc-accent);
}
.o-wc-file-export-text {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}
.o-wc-file-export-title {
  font-size: 13px;
  font-weight: 600;
}
.o-wc-file-export-desc {
  font-size: 12px;
  color: var(--wc-muted);
}
.o-wc-file-recover-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 0;
  border-bottom: 1px solid var(--wc-border);
}
.o-wc-file-recover-row:last-child {
  border-bottom: 0;
}
`;

function errorText(err: unknown): string {
  if (err instanceof Error) return err.message;
  if (typeof err === "string") return err;
  if (err && typeof err === "object") {
    const rec = err as { error?: unknown; message?: unknown };
    if (typeof rec.error === "string") return rec.error;
    if (typeof rec.message === "string") return rec.message;
    try {
      return JSON.stringify(err);
    } catch {
      /* ignore */
    }
  }
  return String(err);
}

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | null> {
  return Promise.race([
    promise.catch(() => null),
    new Promise<null>((resolve) => window.setTimeout(() => resolve(null), ms)),
  ]);
}

export interface WordCraftFileRibbonHandle {
  cleanup: () => void;
  /** Open the custom File ribbon programmatically (idempotent). */
  openRibbon: () => void;
  /** Whether the custom ribbon is currently open. */
  isOpen: () => boolean;
}

export function installWordCraftFileRibbon(
  iframe: HTMLIFrameElement,
  doc: Document,
  getDark: () => boolean,
): WordCraftFileRibbonHandle {
  const noop = (): void => {};
  const body = doc.body;
  if (!body) return { cleanup: noop, openRibbon: noop, isOpen: () => false };
  const ownerDoc = doc;

  const getApi = (): WordCraftApi | null => {
    try {
      const win = iframe.contentWindow as unknown as
        | { wordcraft?: WordCraftApi }
        | null;
      return win?.wordcraft ?? null;
    } catch {
      return null;
    }
  };

  const exec = async (
    command: string,
    params: Record<string, unknown> = {},
  ): Promise<unknown> => {
    const api = getApi();
    if (!api?.execute) throw new Error("WordCraft 尚未就绪");
    const result = await api.execute(command, params);
    if (
      result &&
      typeof result === "object" &&
      "error" in result &&
      (result as { error?: unknown }).error
    ) {
      throw new Error(String((result as { error: unknown }).error));
    }
    return result;
  };

  // ---- root + style ------------------------------------------------------
  const root = ownerDoc.createElement("div");
  root.setAttribute("data-octop-wc-file-root", "1");
  root.setAttribute("data-open", "0");
  const style = ownerDoc.createElement("style");
  style.textContent = STYLE;
  root.appendChild(style);
  body.appendChild(root);

  const applyTheme = () => {
    root.setAttribute(
      "data-octop-wc-theme",
      getDark() ? "dark" : "light",
    );
  };
  applyTheme();

  // ---- toast -------------------------------------------------------------
  let toastEl: HTMLDivElement | null = null;
  let toastTimer: number | null = null;
  const showToast = (message: string, isError = false) => {
    if (toastTimer != null) {
      window.clearTimeout(toastTimer);
      toastTimer = null;
    }
    if (!toastEl) {
      toastEl = ownerDoc.createElement("div");
      toastEl.className = "o-wc-file-toast";
      root.appendChild(toastEl);
    }
    toastEl.setAttribute("data-kind", isError ? "error" : "info");
    toastEl.textContent = message;
    toastTimer = window.setTimeout(() => {
      toastEl?.remove();
      toastEl = null;
      toastTimer = null;
    }, 2800);
  };

  // ---- panel + tabs ------------------------------------------------------
  const panel = ownerDoc.createElement("div");
  panel.setAttribute("data-octop-wc-file-panel", "1");
  panel.setAttribute("role", "toolbar");
  panel.setAttribute("aria-label", "文件");
  const tabbar = ownerDoc.createElement("div");
  tabbar.setAttribute("data-octop-wc-file-tabbar", "1");
  tabbar.setAttribute("role", "tablist");
  const ribbonBody = ownerDoc.createElement("div");
  ribbonBody.setAttribute("data-octop-wc-file-body", "1");
  panel.appendChild(tabbar);
  panel.appendChild(ribbonBody);
  root.appendChild(panel);

  let open = false;
  let modalClose: (() => void) | null = null;
  let modalOnClosed: (() => void) | null = null;
  let activeTabs: Array<{ name: string; label: string }> = TAB_NAMES.slice();

  const closeModal = () => {
    const close = modalClose;
    const onClosed = modalOnClosed;
    modalClose = null;
    modalOnClosed = null;
    close?.();
    onClosed?.();
  };

  const closeRibbon = () => {
    if (!open) return;
    open = false;
    closeModal();
    root.setAttribute("data-open", "0");
  };

  const handleTabClick = (name: string) => {
    closeRibbon();
    if (name === "File") return;
    void exec("ui.tab", { tab: name }).catch(() => {});
  };

  const renderTabs = () => {
    tabbar.textContent = "";
    for (const tab of activeTabs) {
      const btn = ownerDoc.createElement("button");
      btn.type = "button";
      btn.setAttribute("data-octop-wc-file-tab", tab.name);
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", tab.name === "File" ? "true" : "false");
      btn.setAttribute("data-active", tab.name === "File" ? "1" : "0");
      btn.textContent = tab.label;
      btn.title = tab.label;
      btn.addEventListener("click", () => handleTabClick(tab.name));
      tabbar.appendChild(btn);
    }
  };
  renderTabs();

  // ---- commands ----------------------------------------------------------
  const isDirty = async (): Promise<boolean> => {
    const api = getApi();
    if (!api?.uiInspect) return false;
    const res = await withTimeout(api.uiInspect({}), 1000);
    return Boolean(res?.dirty);
  };

  const confirmDiscardIfDirty = async (): Promise<boolean> => {
    if (!(await isDirty())) return true;
    return new Promise<boolean>((resolve) => {
      let settled = false;
      const settle = (value: boolean) => {
        if (settled) return;
        settled = true;
        resolve(value);
      };
      openModal("未保存的修改", {
        onClosed: () => settle(false),
        body: (bodyEl) => {
          const p = ownerDoc.createElement("div");
          p.textContent = "当前文档有未保存的修改，继续将放弃这些修改。";
          bodyEl.appendChild(p);
        },
        footer: (footerEl) => {
          const cancel = ownerDoc.createElement("button");
          cancel.type = "button";
          cancel.className = "o-wc-file-btn-secondary";
          cancel.textContent = "取消";
          cancel.addEventListener("click", () => {
            closeModal();
            settle(false);
          });
          const ok = ownerDoc.createElement("button");
          ok.type = "button";
          ok.className = "o-wc-file-btn-primary";
          ok.textContent = "继续";
          ok.addEventListener("click", () => {
            settle(true);
            closeModal();
          });
          footerEl.append(cancel, ok);
        },
      });
    });
  };

  const openInfoModal = () => {
    const modal = openModal("信息", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-wc-file-hint";
        loading.textContent = "正在读取文档信息…";
        bodyEl.appendChild(loading);
        void exec("file.info", {})
          .then((raw) => {
            if (!modal.isOpen()) return;
            const info = (raw || {}) as {
              path?: string;
              title?: string;
              pages?: number;
              words?: number;
              paragraphs?: number;
              sections?: number;
              comments?: number;
              encrypted?: boolean;
              properties?: {
                creator?: string;
                modified?: string;
              };
            };
            loading.remove();
            const grid = ownerDoc.createElement("div");
            grid.className = "o-wc-file-info-grid";
            const rows: Array<[string, string]> = [
              ["文件名", info.path || info.title || "—"],
              ["页数", String(info.pages ?? "—")],
              ["字数", String(info.words ?? "—")],
              ["段落", String(info.paragraphs ?? "—")],
              ["节", String(info.sections ?? "—")],
              ["批注", String(info.comments ?? "—")],
              ["作者", info.properties?.creator || "—"],
              ["修改时间", info.properties?.modified || "—"],
              ["加密", info.encrypted ? "是" : "否"],
            ];
            for (const [key, value] of rows) {
              const k = ownerDoc.createElement("div");
              k.className = "o-wc-file-info-key";
              k.textContent = key;
              const v = ownerDoc.createElement("div");
              v.className = "o-wc-file-info-value";
              v.textContent = value;
              grid.append(k, v);
            }
            bodyEl.appendChild(grid);
          })
          .catch((err) => {
            if (!modal.isOpen()) return;
            loading.textContent = errorText(err);
          });
      },
      footer: (footerEl) => {
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-wc-file-btn-primary";
        ok.textContent = "关闭";
        ok.addEventListener("click", () => closeModal());
        footerEl.appendChild(ok);
      },
    });
  };

  const openRecoverModal = () => {
    const modal = openModal("恢复未保存的文档", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-wc-file-hint";
        loading.textContent = "正在检查恢复副本…";
        bodyEl.appendChild(loading);
        void exec("file.recover", {})
          .then((raw) => {
            if (!modal.isOpen()) return;
            loading.remove();
            const info = (raw || {}) as {
              enabled?: boolean;
              documents?: Array<{
                id?: string;
                name?: string;
                saved_at?: string;
              }>;
            };
            const hint = ownerDoc.createElement("div");
            hint.className = "o-wc-file-hint";
            if (!info.enabled) {
              hint.textContent =
                "当前浏览器环境不支持本地恢复副本（仅桌面版支持）。";
              bodyEl.appendChild(hint);
              return;
            }
            const docs = Array.isArray(info.documents) ? info.documents : [];
            if (docs.length === 0) {
              hint.textContent = "没有恢复副本。";
              bodyEl.appendChild(hint);
              return;
            }
            for (const item of docs) {
              const row = ownerDoc.createElement("div");
              row.className = "o-wc-file-recover-row";
              const text = ownerDoc.createElement("div");
              const name = ownerDoc.createElement("div");
              name.textContent = String(item.name || "未命名文档");
              const time = ownerDoc.createElement("div");
              time.className = "o-wc-file-hint";
              time.textContent = String(item.saved_at || "");
              text.append(name, time);
              const actions = ownerDoc.createElement("div");
              actions.style.display = "flex";
              actions.style.gap = "6px";
              const restore = ownerDoc.createElement("button");
              restore.type = "button";
              restore.className = "o-wc-file-btn-primary";
              restore.textContent = "恢复";
              restore.addEventListener("click", () => {
                void exec("file.recover", { restore: item.id })
                  .then(() => {
                    closeModal();
                    closeRibbon();
                    showToast("已恢复文档");
                  })
                  .catch((err) => showToast(errorText(err), true));
              });
              const discard = ownerDoc.createElement("button");
              discard.type = "button";
              discard.className = "o-wc-file-btn-secondary";
              discard.textContent = "放弃";
              discard.addEventListener("click", () => {
                void exec("file.recover", { discard: item.id })
                  .then(() => {
                    row.remove();
                  })
                  .catch((err) => showToast(errorText(err), true));
              });
              actions.append(restore, discard);
              row.append(text, actions);
              bodyEl.appendChild(row);
            }
          })
          .catch((err) => {
            if (!modal.isOpen()) return;
            loading.textContent = errorText(err);
          });
      },
      footer: (footerEl) => {
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-wc-file-btn-primary";
        ok.textContent = "关闭";
        ok.addEventListener("click", () => closeModal());
        footerEl.appendChild(ok);
      },
    });
  };

  const openNewModal = () => {
    const now = new Date();
    const pad = (n: number) => String(n).padStart(2, "0");
    const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(
      now.getDate(),
    )}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    let submitNew: (() => Promise<void>) | null = null;
    openModal("新建文档", {
      body: (bodyEl) => {
        const label = ownerDoc.createElement("label");
        const labelText = ownerDoc.createElement("span");
        labelText.className = "o-wc-file-field-label";
        labelText.textContent = "文件名";
        const input = ownerDoc.createElement("input");
        input.className = "o-wc-file-input";
        input.setAttribute("data-wc-file-new-input", "1");
        input.value = `文档-${stamp}.docx`;
        label.append(labelText, input);
        const hint = ownerDoc.createElement("div");
        hint.className = "o-wc-file-hint";
        hint.textContent =
          "将在当前文档所在的工作区目录创建空白文档，并立即绑定到悬浮聊天。";
        const err = ownerDoc.createElement("div");
        err.className = "o-wc-file-error";
        err.style.display = "none";
        bodyEl.append(label, hint, err);
        input.focus();
        input.select();
        const submit = async () => {
          let name = input.value.trim();
          if (!name) {
            err.textContent = "请输入文件名";
            err.style.display = "";
            input.focus();
            return;
          }
          name = name.replace(/[\\/:*?"<>|]/g, "_");
          if (!/\.[a-zA-Z0-9]+$/.test(name)) name += ".docx";
          err.style.display = "none";
          try {
            await exec("file.new", { template: "blank" });
            await exec("file.saveAs", { path: name });
            closeModal();
            closeRibbon();
            showToast(`已新建 ${name}`);
          } catch (errValue) {
            err.textContent = errorText(errValue);
            err.style.display = "";
          }
        };
        input.addEventListener("keydown", (event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            void submit();
          }
        });
        submitNew = submit;
      },
      footer: (footerEl) => {
        const cancel = ownerDoc.createElement("button");
        cancel.type = "button";
        cancel.className = "o-wc-file-btn-secondary";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => closeModal());
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-wc-file-btn-primary";
        ok.textContent = "创建";
        ok.addEventListener("click", () => {
          void submitNew?.();
        });
        footerEl.append(cancel, ok);
      },
    });
  };

  const openSaveAsModal = () => {
    const modal = openModal("另存为", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-wc-file-hint";
        loading.textContent = "正在准备…";
        bodyEl.appendChild(loading);
        void exec("file.info", {})
          .catch(() => null)
          .then((raw) => {
            if (!modal.isOpen()) return;
            loading.remove();
            const info = (raw || {}) as { path?: string };
            const rawPath = String(info.path || "document.docx");
            const base = rawPath.split("/").pop() || "document.docx";
            const match = base.match(/^(.*?)(\.[^.]+)?$/);
            const stem = match?.[1] || "document";
            const ext = match?.[2] || ".docx";
            const label = ownerDoc.createElement("label");
            const labelText = ownerDoc.createElement("span");
            labelText.className = "o-wc-file-field-label";
            labelText.textContent = "文件名";
            const input = ownerDoc.createElement("input");
            input.className = "o-wc-file-input";
            input.setAttribute("data-wc-file-saveas-input", "1");
            input.value = `${stem}-副本${ext}`;
            label.append(labelText, input);
            const hint = ownerDoc.createElement("div");
            hint.className = "o-wc-file-hint";
            hint.textContent = "将保存到当前文档所在的工作区目录。";
            const err = ownerDoc.createElement("div");
            err.className = "o-wc-file-error";
            err.style.display = "none";
            bodyEl.append(label, hint, err);
            input.focus();
            input.select();
            const submit = async () => {
              let name = input.value.trim();
              if (!name) {
                err.textContent = "请输入文件名";
                err.style.display = "";
                input.focus();
                return;
              }
              name = name.replace(/[\\/:*?"<>|]/g, "_");
              if (!/\.[a-zA-Z0-9]+$/.test(name)) name += ".docx";
              err.style.display = "none";
              try {
                await exec("file.saveAs", { path: name });
                closeModal();
                closeRibbon();
                showToast(`已另存为 ${name}`);
              } catch (errValue) {
                err.textContent = errorText(errValue);
                err.style.display = "";
              }
            };
            input.addEventListener("keydown", (event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                void submit();
              }
            });
            (modal as { submit?: () => Promise<void> }).submit = submit;
          });
      },
      footer: (footerEl) => {
        const cancel = ownerDoc.createElement("button");
        cancel.type = "button";
        cancel.className = "o-wc-file-btn-secondary";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => closeModal());
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-wc-file-btn-primary";
        ok.textContent = "保存";
        ok.addEventListener("click", () => {
          void (modal as { submit?: () => Promise<void> }).submit?.();
        });
        footerEl.append(cancel, ok);
      },
    });
  };

  const exportFile = async (
    kind: "pdf" | "png",
    base: string,
    showError: (message: string) => void,
  ) => {
    try {
      if (kind === "pdf") {
        await exec("file.exportPdf", { path: `${base}.pdf` });
        showToast(`已导出 ${base}.pdf 到工作区`);
      } else {
        await exec("file.exportPng", { path: `${base}.png`, page: 1 });
        showToast(`已导出 ${base}.png 到工作区`);
      }
      closeModal();
      closeRibbon();
    } catch (err) {
      showError(errorText(err));
    }
  };

  const openExportModal = () => {
    const modal = openModal("导出", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-wc-file-hint";
        loading.textContent = "正在准备…";
        bodyEl.appendChild(loading);
        void exec("file.info", {})
          .catch(() => null)
          .then((raw) => {
            if (!modal.isOpen()) return;
            loading.remove();
            const info = (raw || {}) as { path?: string };
            const rawPath = String(info.path || "document.docx");
            const base =
              (rawPath.split("/").pop() || "document").replace(/\.[^.]+$/, "") ||
              "document";
            const list = ownerDoc.createElement("div");
            list.className = "o-wc-file-export-list";
            const err = ownerDoc.createElement("div");
            err.className = "o-wc-file-error";
            err.style.display = "none";
            const showError = (message: string) => {
              err.textContent = message;
              err.style.display = "";
            };
            const makeItem = (
              kind: "pdf" | "png",
              title: string,
              desc: string,
              icon: string,
            ) => {
              const btn = ownerDoc.createElement("button");
              btn.type = "button";
              btn.className = "o-wc-file-export-item";
              btn.setAttribute("data-wc-file-export", kind);
              btn.innerHTML = iconSvg(icon, 24);
              const text = ownerDoc.createElement("span");
              text.className = "o-wc-file-export-text";
              const t = ownerDoc.createElement("span");
              t.className = "o-wc-file-export-title";
              t.textContent = title;
              const d = ownerDoc.createElement("span");
              d.className = "o-wc-file-export-desc";
              d.textContent = desc;
              text.append(t, d);
              btn.appendChild(text);
              btn.addEventListener("click", () => {
                void exportFile(kind, base, showError);
              });
              return btn;
            };
            list.append(
              makeItem(
                "pdf",
                "导出为 PDF",
                `生成 ${base}.pdf 到工作区`,
                "pdf",
              ),
              makeItem(
                "png",
                "导出为 PNG",
                `导出当前页为 ${base}.png`,
                "image",
              ),
            );
            bodyEl.append(list, err);
          });
      },
      footer: (footerEl) => {
        const cancel = ownerDoc.createElement("button");
        cancel.type = "button";
        cancel.className = "o-wc-file-btn-secondary";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => closeModal());
        footerEl.appendChild(cancel);
      },
    });
  };

  const openOptionsModal = () => {
    const modal = openModal("选项", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-wc-file-hint";
        loading.textContent = "正在读取选项…";
        bodyEl.appendChild(loading);
        const api = getApi();
        const inspectPromise = api?.uiInspect
          ? api.uiInspect({})
          : Promise.resolve(null);
        void withTimeout(inspectPromise, 1500).then((res) => {
          if (!modal.isOpen()) return;
          loading.remove();
          const uiState = res?.ui || {};
          const editing = uiState.editing || {};
          const marks = editing.marks || {};
          const makeField = (labelText: string, value: string) => {
            const label = ownerDoc.createElement("label");
            const span = ownerDoc.createElement("span");
            span.className = "o-wc-file-field-label";
            span.textContent = labelText;
            const input = ownerDoc.createElement("input");
            input.className = "o-wc-file-input";
            input.value = value;
            label.append(span, input);
            return { label, input };
          };
          const authorField = makeField("用户名", uiState.author || "");
          const initialsField = makeField("缩写", uiState.initials || "");
          const makeCheck = (labelText: string, checked: boolean) => {
            const label = ownerDoc.createElement("label");
            label.className = "o-wc-file-check-row";
            const input = ownerDoc.createElement("input");
            input.type = "checkbox";
            input.checked = checked;
            const span = ownerDoc.createElement("span");
            span.textContent = labelText;
            label.append(input, span);
            return { label, input };
          };
          const spelling = makeCheck(
            "检查拼写",
            editing.checkSpelling !== false,
          );
          const replaceSel = makeCheck(
            "键入时替换选定内容",
            editing.typingReplacesSelection !== false,
          );
          const paragraphMarks = makeCheck(
            "显示段落标记",
            Boolean(marks.paragraphs),
          );
          const err = ownerDoc.createElement("div");
          err.className = "o-wc-file-error";
          err.style.display = "none";
          bodyEl.append(
            authorField.label,
            initialsField.label,
            spelling.label,
            replaceSel.label,
            paragraphMarks.label,
            err,
          );
          const submit = async () => {
            err.style.display = "none";
            const params: Record<string, unknown> = {
              author: authorField.input.value.trim(),
              initials: initialsField.input.value.trim(),
              checkSpelling: spelling.input.checked,
              typingReplacesSelection: replaceSel.input.checked,
              marks: {
                ...marks,
                paragraphs: paragraphMarks.input.checked,
              },
            };
            try {
              await exec("file.options", params);
              closeModal();
              showToast("已保存设置");
            } catch (errValue) {
              err.textContent = errorText(errValue);
              err.style.display = "";
            }
          };
          (modal as { submit?: () => Promise<void> }).submit = submit;
          authorField.input.addEventListener("keydown", (event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void submit();
            }
          });
        });
      },
      footer: (footerEl) => {
        const cancel = ownerDoc.createElement("button");
        cancel.type = "button";
        cancel.className = "o-wc-file-btn-secondary";
        cancel.textContent = "取消";
        cancel.addEventListener("click", () => closeModal());
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-wc-file-btn-primary";
        ok.textContent = "保存";
        ok.addEventListener("click", () => {
          void (modal as { submit?: () => Promise<void> }).submit?.();
        });
        footerEl.append(cancel, ok);
      },
    });
  };

  const openLocalFile = () => {
    const input = ownerDoc.createElement("input");
    input.type = "file";
    input.accept = ".docx,.doc,.odt,.rtf,.txt,.md";
    input.style.display = "none";
    ownerDoc.body.appendChild(input);
    input.addEventListener("change", () => {
      const file = input.files?.[0];
      if (!file) {
        input.remove();
        return;
      }
      void (async () => {
        try {
          const dataUrl = await new Promise<string>((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result || ""));
            reader.onerror = () =>
              reject(reader.error || new Error("读取文件失败"));
            reader.readAsDataURL(file);
          });
          const comma = dataUrl.indexOf(",");
          const base64 = comma >= 0 ? dataUrl.slice(comma + 1) : "";
          await exec("file.open", { path: file.name, data: base64 });
          closeRibbon();
          showToast(`已打开 ${file.name}`);
        } catch (err) {
          showToast(errorText(err), true);
        } finally {
          input.remove();
        }
      })();
    });
    input.click();
  };

  const runCommand = (action: () => Promise<void> | void) => {
    void Promise.resolve()
      .then(action)
      .catch((err) => showToast(errorText(err), true));
  };

  const commandDefs: Record<
    string,
    { label: string; icon: string; title: string; onClick: () => void }
  > = {
    new: {
      label: "新建",
      icon: "new",
      title: "新建空白文档",
      onClick: () =>
        runCommand(async () => {
          if (!(await confirmDiscardIfDirty())) return;
          openNewModal();
        }),
    },
    open: {
      label: "打开",
      icon: "open",
      title: "打开本地文档",
      onClick: () =>
        runCommand(async () => {
          if (!(await confirmDiscardIfDirty())) return;
          openLocalFile();
        }),
    },
    info: {
      label: "信息",
      icon: "info",
      title: "文档信息",
      onClick: openInfoModal,
    },
    recover: {
      label: "恢复",
      icon: "recover",
      title: "恢复未保存的文档",
      onClick: openRecoverModal,
    },
    save: {
      label: "保存",
      icon: "save",
      title: "保存到工作区",
      onClick: () =>
        runCommand(async () => {
          await exec("file.save", {});
          closeRibbon();
        }),
    },
    saveAs: {
      label: "另存为",
      icon: "saveAs",
      title: "另存为",
      onClick: openSaveAsModal,
    },
    print: {
      label: "打印",
      icon: "print",
      title: "打印",
      onClick: () =>
        runCommand(async () => {
          await exec("file.print", {});
          closeRibbon();
        }),
    },
    export: {
      label: "导出",
      icon: "export",
      title: "导出 PDF / PNG",
      onClick: openExportModal,
    },
    close: {
      label: "关闭",
      icon: "close",
      title: "关闭文档",
      onClick: () =>
        runCommand(async () => {
          if (!(await confirmDiscardIfDirty())) return;
          await exec("file.close", {});
          closeRibbon();
        }),
    },
    options: {
      label: "选项",
      icon: "options",
      title: "选项",
      onClick: openOptionsModal,
    },
  };

  const createCommandButton = (
    id: string,
    large: boolean,
  ): HTMLButtonElement => {
    const def = commandDefs[id];
    const btn = ownerDoc.createElement("button");
    btn.type = "button";
    btn.className = `o-wc-file-btn ${
      large ? "o-wc-file-btn-large" : "o-wc-file-btn-small"
    }`;
    btn.setAttribute("data-wc-file-command", id);
    btn.title = def.title;
    btn.setAttribute("aria-label", def.label);
    btn.innerHTML = `${iconSvg(def.icon, large ? 26 : 16)}<span>${def.label}</span>`;
    btn.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      def.onClick();
    });
    return btn;
  };

  const groupDefs: Array<{
    label: string;
    large: string[];
    stack: string[];
  }> = [
    { label: "文件操作", large: ["new"], stack: ["open", "save", "saveAs"] },
    { label: "文档", large: ["info"], stack: ["recover", "close"] },
    { label: "输出", large: ["print", "export"], stack: [] },
    { label: "设置", large: ["options"], stack: [] },
  ];

  const renderRibbonBody = () => {
    ribbonBody.textContent = "";
    groupDefs.forEach((groupDef, index) => {
      if (index > 0) {
        const divider = ownerDoc.createElement("div");
        divider.setAttribute("data-octop-wc-file-divider", "1");
        divider.className = "";
        divider.style.cssText =
          "width:1px;align-self:stretch;margin:4px 0 17px;background:var(--wc-border);flex:0 0 1px;";
        ribbonBody.appendChild(divider);
      }
      const group = ownerDoc.createElement("div");
      group.setAttribute("data-octop-wc-file-group", groupDef.label);
      group.style.cssText =
        "display:flex;flex-direction:column;justify-content:space-between;padding:0 10px;min-width:0;";
      const content = ownerDoc.createElement("div");
      content.style.cssText =
        "flex:1;min-height:0;display:flex;align-items:center;gap:2px;";
      for (const id of groupDef.large) {
        content.appendChild(createCommandButton(id, true));
      }
      if (groupDef.stack.length > 0) {
        const stack = ownerDoc.createElement("div");
        stack.style.cssText =
          "display:flex;flex-direction:column;justify-content:center;gap:2px;";
        for (const id of groupDef.stack) {
          stack.appendChild(createCommandButton(id, false));
        }
        content.appendChild(stack);
      }
      const label = ownerDoc.createElement("div");
      label.textContent = groupDef.label;
      label.style.cssText =
        "flex:0 0 15px;line-height:15px;text-align:center;color:var(--wc-muted);font-size:11px;white-space:nowrap;";
      group.append(content, label);
      ribbonBody.appendChild(group);
    });
  };
  renderRibbonBody();

  // ---- modal helper ------------------------------------------------------
  function openModal(
    title: string,
    options: {
      body: (bodyEl: HTMLDivElement) => void;
      footer?: (footerEl: HTMLDivElement) => void;
      onClosed?: () => void;
    },
  ): { isOpen: () => boolean } {
    closeModal();
    const backdrop = ownerDoc.createElement("div");
    backdrop.className = "o-wc-file-modal-backdrop";
    backdrop.setAttribute("data-octop-wc-file-modal", "1");
    const card = ownerDoc.createElement("div");
    card.className = "o-wc-file-modal";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true");
    const header = ownerDoc.createElement("div");
    header.className = "o-wc-file-modal-header";
    const titleEl = ownerDoc.createElement("span");
    titleEl.textContent = title;
    const xBtn = ownerDoc.createElement("button");
    xBtn.type = "button";
    xBtn.className = "o-wc-file-modal-x";
    xBtn.setAttribute("aria-label", "关闭");
    xBtn.textContent = "×";
    header.append(titleEl, xBtn);
    const bodyEl = ownerDoc.createElement("div");
    bodyEl.className = "o-wc-file-modal-body";
    const footerEl = ownerDoc.createElement("div");
    footerEl.className = "o-wc-file-modal-footer";
    card.append(header, bodyEl, footerEl);
    backdrop.appendChild(card);
    root.appendChild(backdrop);

    let closed = false;
    const close = () => {
      if (closed) return;
      closed = true;
      backdrop.remove();
    };
    modalClose = close;
    modalOnClosed = options.onClosed ?? null;
    xBtn.addEventListener("click", () => {
      closeModal();
    });
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) closeModal();
    });
    options.body(bodyEl);
    options.footer?.(footerEl);
    if (!footerEl.childElementCount) footerEl.remove();
    return {
      isOpen: () => !closed,
      // allow caller to attach submit handler via property assignment
    } as { isOpen: () => boolean };
  }

  // ---- open / close + File tab interception ------------------------------
  const openRibbon = () => {
    if (open) return;
    open = true;
    applyTheme();
    root.setAttribute("data-open", "1");
    const api = getApi();
    if (api?.uiInspect) {
      void withTimeout(api.uiInspect({}), 1200).then((res) => {
        if (!open || !res) return;
        const tabs = res.ui?.ribbon?.tabs;
        if (Array.isArray(tabs)) {
          const next: Array<{ name: string; label: string }> = [
            { name: "File", label: "文件" },
          ];
          for (const item of tabs) {
            if (!item?.name || item.hidden) continue;
            next.push({
              name: item.name,
              label: TAB_NAMES.find((t) => t.name === item.name)?.label ||
                EXTRA_TAB_LABELS[item.name] ||
                item.name,
            });
          }
          activeTabs = next;
          renderTabs();
        }
        const top = Array.isArray(res.canvasRect)
          ? Number(res.canvasRect[1])
          : NaN;
        if (Number.isFinite(top) && top > 70) {
          panel.style.height = `${Math.max(104, Math.min(220, Math.round(top - 30)))}px`;
        }
        if (res.ui?.backstage) {
          void api.execute?.("ui.backstage", { value: false }).catch(() => {});
        }
      });
    }
  };

  const canvas =
    ownerDoc.querySelector<HTMLCanvasElement>("canvas#wordcraft_canvas") ||
    ownerDoc.querySelector<HTMLCanvasElement>("canvas");

  const isFileTabPoint = (event: MouseEvent): boolean => {
    const target = event.target as Element | null;
    const targetCanvas =
      target && typeof target.closest === "function"
        ? target.closest("canvas")
        : null;
    const el = (targetCanvas as HTMLCanvasElement | null) || canvas;
    if (!el) return false;
    const rect = el.getBoundingClientRect();
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;
    return x >= 7 && x <= 52 && y >= 30 && y <= 60;
  };

  const interceptFileClick = (event: Event) => {
    const mouse = event as MouseEvent;
    if (!mouse.isTrusted) return;
    const target = mouse.target as Node | null;
    if (target && root.contains(target)) return;
    if (!isFileTabPoint(mouse)) return;
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    if (
      (event.type === "pointerdown" || event.type === "mousedown") &&
      !open
    ) {
      openRibbon();
    }
  };

  const closeOnOutsideClick = (event: MouseEvent) => {
    if (!open || modalClose) return;
    const target = event.target as Node | null;
    if (target && root.contains(target)) return;
    if (isFileTabPoint(event)) return;
    closeRibbon();
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== "Escape") return;
    if (modalClose) {
      event.preventDefault();
      event.stopPropagation();
      closeModal();
      return;
    }
    if (open) {
      event.preventDefault();
      event.stopPropagation();
      closeRibbon();
    }
  };

  for (const type of [
    "pointerdown",
    "mousedown",
    "pointerup",
    "mouseup",
    "click",
  ]) {
    ownerDoc.addEventListener(type, interceptFileClick, true);
  }
  ownerDoc.addEventListener("pointerdown", closeOnOutsideClick, true);
  ownerDoc.addEventListener("keydown", onKeyDown, true);

  const unscheduleTheme = scheduleWordcraftTask({
    key: "wc-file-ribbon-theme",
    everyMs: 500,
    hiddenEveryMs: 2000,
    fn: () => {
      const next = getDark();
      const current = root.getAttribute("data-octop-wc-theme");
      if ((next ? "dark" : "light") !== current) applyTheme();
    },
  });

  return {
    cleanup: () => {
    unscheduleTheme();
    if (toastTimer != null) window.clearTimeout(toastTimer);
    for (const type of [
      "pointerdown",
      "mousedown",
      "pointerup",
      "mouseup",
      "click",
    ]) {
      ownerDoc.removeEventListener(type, interceptFileClick, true);
    }
    ownerDoc.removeEventListener("pointerdown", closeOnOutsideClick, true);
    ownerDoc.removeEventListener("keydown", onKeyDown, true);
    modalClose = null;
    modalOnClosed = null;
    try {
      root.remove();
    } catch {
      /* iframe already gone */
    }
    },
    openRibbon: () => openRibbon(),
    isOpen: () => open,
  };
}
