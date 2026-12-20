/**
 * File-tab ribbon for the embedded DeckCraft / GridCraft web apps.
 *
 * Both apps' native File tab opens a full-page Backstage with a left
 * navigation column (Home / New / Open / Info / Save / Save As / Print /
 * Export / Close / About (or Account) / Options). Mirrors the WordCraft File
 * ribbon: clicks on the File tab are intercepted, the native Backstage is
 * closed, and an in-place ribbon (tab strip + command groups) is rendered on
 * top of the window. Home / About / Discord entries are intentionally absent.
 */

import { scheduleWordcraftTask } from "./wordcraftScheduler";

export type RibbonCraft = "deckcraft" | "gridcraft";

interface RibbonInspect {
  ui?: {
    tab?: string;
    ribbonTab?: string;
    language?: string;
    qat?: Array<{ id?: string }>;
    [key: string]: unknown;
  };
  backstage?: unknown;
  dirty?: boolean;
  documents?: Array<{ dirty?: boolean; title?: string; path?: string }>;
  [key: string]: unknown;
}

interface CraftApi {
  execute?: (
    command: string,
    params?: Record<string, unknown>,
  ) => Promise<unknown>;
  uiInspect?: (params: Record<string, unknown>) => Promise<RibbonInspect>;
  docInspect?: (params: Record<string, unknown>) => Promise<Record<string, unknown>>;
}

interface HostSaveWindow extends Window {
  __octopCraftSave?: (data: Record<string, unknown>) => Promise<unknown> | unknown;
}

const ICONS: Record<string, string> = {
  new: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M9 15h6"/><path d="M12 12v6"/>',
  open: '<path d="m6 14 1.5-2.9A2 2 0 0 1 9.24 10H20a2 2 0 0 1 1.94 2.5l-1.54 6a2 2 0 0 1-1.95 1.5H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3.9a2 2 0 0 1 1.69.9l.81 1.2a2 2 0 0 0 1.67.9H18a2 2 0 0 1 2 2v2"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
  saveAs: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2h-7"/><path d="M5 3h10"/><path d="M7 3v4a1 1 0 0 0 1 1h5"/><path d="M3 15h9"/><path d="m9 12 3 3-3 3"/><path d="M5 21h2"/>',
  print: '<path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><path d="M6 14h12v8H6z"/><path d="M6 9V3h12v6"/>',
  export: '<path d="M4 22h14a2 2 0 0 0 2-2V7l-5-5H6a2 2 0 0 0-2 2v4"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M2 15h10"/><path d="m9 12 3 3-3 3"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  options: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
};

function iconSvg(name: string, size: number): string {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${
    ICONS[name] || ""
  }</svg>`;
}

const STYLE = `
[data-octop-cf-root] {
  position: fixed;
  inset: 0;
  z-index: 2147483100;
  pointer-events: none;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans SC",
    "Microsoft YaHei", sans-serif;
  font-size: 12px;
  line-height: 1.4;
  color: #1f1f1f;
}
[data-octop-cf-root][data-octop-cf-theme="light"] {
  --cf-tabbar: #f3f3f3;
  --cf-body: #f9f9f9;
  --cf-card: #ffffff;
  --cf-text: #1f1f1f;
  --cf-muted: #6b7280;
  --cf-border: #d9d9d9;
  --cf-hover: rgba(0, 0, 0, 0.06);
  --cf-active: rgba(0, 0, 0, 0.1);
  --cf-accent: #217346;
}
[data-octop-cf-root][data-octop-cf-theme="dark"] {
  --cf-tabbar: #202020;
  --cf-body: #2b2b2b;
  --cf-card: #242424;
  --cf-text: #ececec;
  --cf-muted: #a3a3a3;
  --cf-border: #474747;
  --cf-hover: rgba(255, 255, 255, 0.08);
  --cf-active: rgba(255, 255, 255, 0.14);
  --cf-accent: #4ade80;
}
[data-octop-cf-root] button { font-family: inherit; }
[data-octop-cf-panel] {
  display: none;
  position: absolute;
  left: 0;
  right: 0;
  top: 30px;
  height: 128px;
  flex-direction: column;
  pointer-events: auto;
  background: var(--cf-body);
  color: var(--cf-text);
  box-sizing: border-box;
  box-shadow: inset 0 -1px 0 var(--cf-border);
}
[data-octop-cf-root][data-open="1"] [data-octop-cf-panel] { display: flex; }
[data-octop-cf-tabbar] {
  height: 30px;
  flex: 0 0 30px;
  box-sizing: border-box;
  display: flex;
  align-items: stretch;
  gap: 1px;
  padding: 0 8px;
  background: var(--cf-tabbar);
  border-bottom: 1px solid var(--cf-border);
  overflow: hidden;
}
[data-octop-cf-tab] {
  position: relative;
  height: 100%;
  padding: 0 12px;
  border: 0;
  background: transparent;
  color: var(--cf-text);
  font-size: 13px;
  cursor: pointer;
  white-space: nowrap;
  flex: 0 0 auto;
}
[data-octop-cf-tab]:hover { background: var(--cf-hover); }
[data-octop-cf-tab][data-active="1"] { color: var(--cf-accent); font-weight: 600; }
[data-octop-cf-tab][data-active="1"]::after {
  content: "";
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 0;
  height: 3px;
  border-radius: 2px 2px 0 0;
  background: var(--cf-accent);
}
[data-octop-cf-body] {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: stretch;
  padding: 5px 8px 2px;
  background: var(--cf-body);
  overflow: hidden;
  box-sizing: border-box;
}
[data-octop-cf-group] {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 0 10px;
  min-width: 0;
}
[data-octop-cf-group-content] {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  gap: 2px;
}
[data-octop-cf-group-stack] {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
}
[data-octop-cf-group-label] {
  flex: 0 0 15px;
  line-height: 15px;
  text-align: center;
  color: var(--cf-muted);
  font-size: 11px;
  white-space: nowrap;
}
[data-octop-cf-divider] {
  width: 1px;
  align-self: stretch;
  margin: 4px 0 17px;
  background: var(--cf-border);
  flex: 0 0 1px;
}
.o-cf-btn {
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
.o-cf-btn:hover { background: var(--cf-hover); }
.o-cf-btn:active { background: var(--cf-active); }
.o-cf-btn-large {
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  min-width: 58px;
  height: 62px;
  padding: 4px 8px;
  font-size: 12px;
}
.o-cf-btn-small {
  flex-direction: row;
  justify-content: flex-start;
  gap: 6px;
  height: 24px;
  padding: 0 8px;
  font-size: 12px;
}
.o-cf-toast {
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
.o-cf-toast[data-kind="error"] { background: #b42318; }
.o-cf-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 2147483200;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.3);
  pointer-events: auto;
}
.o-cf-modal {
  width: min(440px, calc(100vw - 32px));
  max-height: min(560px, calc(100vh - 64px));
  display: flex;
  flex-direction: column;
  background: var(--cf-card);
  color: var(--cf-text);
  border: 1px solid var(--cf-border);
  border-radius: 12px;
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.34);
  overflow: hidden;
  font-size: 13px;
}
.o-cf-modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px 10px;
  font-size: 15px;
  font-weight: 600;
  border-bottom: 1px solid var(--cf-border);
}
.o-cf-modal-x {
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
.o-cf-modal-x:hover { background: var(--cf-hover); }
.o-cf-modal-body {
  padding: 14px;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.o-cf-modal-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 14px 12px;
  border-top: 1px solid var(--cf-border);
}
.o-cf-btn-primary, .o-cf-btn-secondary {
  height: 30px;
  padding: 0 12px;
  border-radius: 6px;
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  flex: 0 0 auto;
}
.o-cf-btn-primary {
  border: 1px solid var(--cf-accent);
  background: var(--cf-accent);
  color: #fff;
}
.o-cf-btn-secondary {
  border: 1px solid var(--cf-border);
  background: transparent;
  color: var(--cf-text);
}
.o-cf-btn-secondary:hover { background: var(--cf-hover); }
.o-cf-info-grid {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 7px 12px;
  align-items: baseline;
}
.o-cf-info-key { color: var(--cf-muted); font-size: 12px; }
.o-cf-info-value { min-width: 0; overflow-wrap: anywhere; font-size: 12px; }
.o-cf-field-label {
  font-size: 12px;
  color: var(--cf-muted);
  margin-bottom: 4px;
  display: block;
}
.o-cf-input {
  width: 100%;
  height: 32px;
  box-sizing: border-box;
  border: 1px solid var(--cf-border);
  border-radius: 6px;
  padding: 0 9px;
  background: var(--cf-card);
  color: var(--cf-text);
  font: inherit;
  font-size: 13px;
  outline: none;
}
.o-cf-input:focus { border-color: var(--cf-accent); }
.o-cf-hint { font-size: 12px; color: var(--cf-muted); line-height: 1.5; }
.o-cf-error { font-size: 12px; color: #d4380d; line-height: 1.5; }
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

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function base64ToBytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
  return out;
}

async function readFileBase64(file: File): Promise<string> {
  const buffer = await file.arrayBuffer();
  return bytesToBase64(new Uint8Array(buffer));
}

function sanitizeFileName(name: string, fallbackExt: string): string {
  let value = name.trim().replace(/[\\/:*?"<>|]/g, "_");
  if (!value) value = `未命名${fallbackExt}`;
  return value;
}

function extOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

function stemOf(name: string, fallback = "未命名"): string {
  const base = name.replace(/\\/g, "/").split("/").pop() || name;
  const dot = base.lastIndexOf(".");
  return (dot >= 0 ? base.slice(0, dot) : base) || fallback;
}

interface TabDef {
  id: string;
  label: string;
}

const TABS: Record<RibbonCraft, TabDef[]> = {
  deckcraft: [
    { id: "File", label: "文件" },
    { id: "Home", label: "开始" },
    { id: "Insert", label: "插入" },
    { id: "Draw", label: "绘图" },
    { id: "Design", label: "设计" },
    { id: "Transitions", label: "切换" },
    { id: "Animations", label: "动画" },
    { id: "Slide Show", label: "幻灯片放映" },
    { id: "Record", label: "录制" },
    { id: "Review", label: "审阅" },
    { id: "View", label: "视图" },
  ],
  gridcraft: [
    { id: "File", label: "文件" },
    { id: "Home", label: "开始" },
    { id: "Insert", label: "插入" },
    { id: "Draw", label: "绘图" },
    { id: "Page Layout", label: "页面布局" },
    { id: "Formulas", label: "公式" },
    { id: "Data", label: "数据" },
    { id: "Review", label: "审阅" },
    { id: "View", label: "视图" },
    { id: "Automate", label: "自动化" },
  ],
};

export interface CraftFileRibbonHandle {
  cleanup: () => void;
  openRibbon: () => void;
  isOpen: () => boolean;
}

export function installCraftFileRibbon(
  iframe: HTMLIFrameElement,
  craft: RibbonCraft,
  doc: Document,
  getDark: () => boolean,
): CraftFileRibbonHandle {
  const noop = (): void => {};
  const body = doc.body;
  if (!body) return { cleanup: noop, openRibbon: noop, isOpen: () => false };
  const ownerDoc = doc;
  const existing = ownerDoc.querySelector("[data-octop-cf-root]");
  if (existing) existing.remove();

  const getApi = (): CraftApi | null => {
    try {
      const win = iframe.contentWindow as unknown as
        | Record<string, CraftApi | undefined>
        | null;
      return win?.[craft] ?? null;
    } catch {
      return null;
    }
  };

  const exec = async (
    command: string,
    params: Record<string, unknown> = {},
  ): Promise<unknown> => {
    const api = getApi();
    if (!api?.execute) throw new Error("编辑器尚未就绪");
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

  const getUi = async (): Promise<RibbonInspect | null> => {
    const api = getApi();
    if (!api?.uiInspect) return null;
    return withTimeout(api.uiInspect({}), 1200);
  };

  // ---- root + style ------------------------------------------------------
  const root = ownerDoc.createElement("div");
  root.setAttribute("data-octop-cf-root", "1");
  root.setAttribute("data-open", "0");
  const style = ownerDoc.createElement("style");
  style.textContent = STYLE;
  root.appendChild(style);
  body.appendChild(root);

  const applyTheme = () => {
    root.setAttribute(
      "data-octop-cf-theme",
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
      toastEl.className = "o-cf-toast";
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

  // ---- modal helper ------------------------------------------------------
  interface ModalHandle {
    isOpen: () => boolean;
    close: () => void;
    setSubmit: (fn: (() => Promise<void> | void) | null) => void;
    submit: () => void;
  }
  let modalClose: (() => void) | null = null;
  const closeModal = () => {
    const close = modalClose;
    modalClose = null;
    close?.();
  };

  function openModal(
    title: string,
    options: {
      body: (bodyEl: HTMLDivElement) => void;
      footer?: (footerEl: HTMLDivElement, modal: ModalHandle) => void;
      onClosed?: () => void;
    },
  ): ModalHandle {
    closeModal();
    const backdrop = ownerDoc.createElement("div");
    backdrop.className = "o-cf-modal-backdrop";
    backdrop.setAttribute("data-octop-cf-modal", "1");
    const card = ownerDoc.createElement("div");
    card.className = "o-cf-modal";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-modal", "true");
    const header = ownerDoc.createElement("div");
    header.className = "o-cf-modal-header";
    const titleEl = ownerDoc.createElement("span");
    titleEl.textContent = title;
    const xBtn = ownerDoc.createElement("button");
    xBtn.type = "button";
    xBtn.className = "o-cf-modal-x";
    xBtn.setAttribute("aria-label", "关闭");
    xBtn.textContent = "×";
    header.append(titleEl, xBtn);
    const bodyEl = ownerDoc.createElement("div");
    bodyEl.className = "o-cf-modal-body";
    const footerEl = ownerDoc.createElement("div");
    footerEl.className = "o-cf-modal-footer";
    card.append(header, bodyEl, footerEl);
    backdrop.appendChild(card);
    root.appendChild(backdrop);

    let closed = false;
    let submitFn: (() => Promise<void> | void) | null = null;
    const onClosed = options.onClosed;
    const close = () => {
      if (closed) return;
      closed = true;
      if (modalClose === close) modalClose = null;
      backdrop.remove();
      onClosed?.();
    };
    const handle: ModalHandle = {
      isOpen: () => !closed,
      close,
      setSubmit: (fn) => {
        submitFn = fn;
      },
      submit: () => {
        void Promise.resolve()
          .then(() => submitFn?.())
          .catch((err) => showToast(errorText(err), true));
      },
    };
    modalClose = close;
    xBtn.addEventListener("click", () => handle.close());
    backdrop.addEventListener("click", (event) => {
      if (event.target === backdrop) handle.close();
    });
    options.body(bodyEl);
    options.footer?.(footerEl, handle);
    if (!footerEl.childElementCount) footerEl.remove();
    return handle;
  }

  const makeField = (
    labelText: string,
    input: HTMLElement,
  ): HTMLLabelElement => {
    const label = ownerDoc.createElement("label");
    const span = ownerDoc.createElement("span");
    span.className = "o-cf-field-label";
    span.textContent = labelText;
    label.append(span, input);
    return label;
  };

  const makeInput = (value: string): HTMLInputElement => {
    const input = ownerDoc.createElement("input");
    input.className = "o-cf-input";
    input.value = value;
    return input;
  };

  const appendFooterButtons = (
    footerEl: HTMLDivElement,
    modal: ModalHandle,
    okLabel: string,
    onOk: () => void,
  ) => {
    const cancel = ownerDoc.createElement("button");
    cancel.type = "button";
    cancel.className = "o-cf-btn-secondary";
    cancel.textContent = "取消";
    cancel.addEventListener("click", () => modal.close());
    const ok = ownerDoc.createElement("button");
    ok.type = "button";
    ok.className = "o-cf-btn-primary";
    ok.textContent = okLabel;
    ok.addEventListener("click", onOk);
    footerEl.append(cancel, ok);
  };

  // ---- shared app helpers ------------------------------------------------
  const isDirty = async (): Promise<boolean> => {
    const res = await getUi();
    if (!res) return false;
    if (res.dirty) return true;
    return (res.documents || []).some((item) => item?.dirty);
  };

  const confirmDirty = async (): Promise<boolean> => {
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
        footer: (footerEl, modal) => {
          const cancel = ownerDoc.createElement("button");
          cancel.type = "button";
          cancel.className = "o-cf-btn-secondary";
          cancel.textContent = "取消";
          cancel.addEventListener("click", () => {
            modal.close();
            settle(false);
          });
          const ok = ownerDoc.createElement("button");
          ok.type = "button";
          ok.className = "o-cf-btn-primary";
          ok.textContent = "继续";
          ok.addEventListener("click", () => {
            settle(true);
            modal.close();
          });
          footerEl.append(cancel, ok);
        },
      });
    });
  };

  const docMeta = async (): Promise<{ name: string; path: string }> => {
    const api = getApi();
    let path = "";
    let title = "";
    if (api?.docInspect) {
      try {
        const info = await withTimeout(api.docInspect({}), 1000);
        if (info) {
          path = String(
            (info as { path?: unknown }).path ??
              (info as { title?: unknown }).title ??
              "",
          );
          title = String((info as { title?: unknown }).title ?? "");
        }
      } catch {
        /* ignore */
      }
    }
    if (!path) {
      const ui = await getUi();
      const docs = ui?.documents || [];
      const active = docs.find((item) => item?.path) || docs[0];
      if (active) {
        path = String(active.path || active.title || "");
        title = title || String(active.title || "");
      }
    }
    const rawName = path.replace(/\\/g, "/").split("/").pop() || title;
    return { name: rawName, path };
  };

  const pickLocalFile = (
    accept: string,
    onPicked: (name: string, base64: string) => Promise<void>,
  ) => {
    const input = ownerDoc.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.style.display = "none";
    ownerDoc.body.appendChild(input);
    const done = () => input.remove();
    input.addEventListener("change", () => {
      const file = input.files?.[0];
      if (!file) {
        done();
        return;
      }
      void (async () => {
        try {
          const base64 = await readFileBase64(file);
          await onPicked(file.name, base64);
        } catch (err) {
          showToast(errorText(err), true);
        } finally {
          done();
        }
      })();
    });
    input.click();
  };

  const downloadFile = (name: string, bytes: Uint8Array) => {
    const blob = new Blob([bytes], { type: "application/octet-stream" });
    const url = URL.createObjectURL(blob);
    const anchor = ownerDoc.createElement("a");
    anchor.href = url;
    anchor.download = name;
    anchor.style.display = "none";
    ownerDoc.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 2000);
  };

  const saveCopy = async (
    name: string,
    bytes: Uint8Array,
  ): Promise<"workspace" | "download"> => {
    const win = iframe.contentWindow as unknown as HostSaveWindow | null;
    const hostSave = win?.__octopCraftSave;
    if (typeof hostSave === "function") {
      await Promise.resolve(
        hostSave({ type: `${craft}:save`, name, saveAs: false, bytes }),
      );
      return "workspace";
    }
    downloadFile(name, bytes);
    return "download";
  };

  const runCommand = (action: () => Promise<void> | void) => {
    void Promise.resolve()
      .then(action)
      .catch((err) => showToast(errorText(err), true));
  };

  const closeNativeBackstage = () => {
    if (craft === "deckcraft") {
      void exec("app.backstage", { on: false }).catch(() => {});
    } else {
      void exec("ui.backstage", { page: "" }).catch(() => {});
    }
  };

  // ---- app-specific commands --------------------------------------------
  const closeRibbonRef: { current: () => void } = { current: () => {} };

  const infoRows = (
    bodyEl: HTMLDivElement,
    rows: Array<[string, string]>,
  ) => {
    const grid = ownerDoc.createElement("div");
    grid.className = "o-cf-info-grid";
    for (const [key, value] of rows) {
      const k = ownerDoc.createElement("div");
      k.className = "o-cf-info-key";
      k.textContent = key;
      const v = ownerDoc.createElement("div");
      v.className = "o-cf-info-value";
      v.textContent = value || "—";
      grid.append(k, v);
    }
    bodyEl.appendChild(grid);
  };

  const openDeckInfo = () => {
    const modal = openModal("信息", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-cf-hint";
        loading.textContent = "正在读取文档信息…";
        bodyEl.appendChild(loading);
        void exec("file.info", {})
          .then((raw) => {
            if (!modal.isOpen()) return;
            loading.remove();
            const info = (raw || {}) as {
              title?: string;
              path?: string;
              format?: string;
              dirty?: boolean;
              slides?: number;
              hiddenSlides?: number;
              sections?: unknown[];
              bytes?: number;
              properties?: {
                title?: string;
                author?: string;
                modifiers?: string;
                modified?: string;
                created?: string;
              };
            };
            const bytes = info.bytes ?? 0;
            const size = bytes > 0 ? `${Math.round(bytes / 102.4) / 10} KB` : "—";
            infoRows(bodyEl, [
              ["文件名", info.path || info.title || "—"],
              ["格式", info.format || "—"],
              ["幻灯片", String(info.slides ?? "—")],
              ["隐藏页", String(info.hiddenSlides ?? 0)],
              ["节", String(Array.isArray(info.sections) ? info.sections.length : "—")],
              ["大小", size],
              ["标题", info.properties?.title || "—"],
              ["作者", info.properties?.author || "—"],
              ["修改时间", info.properties?.modified || "—"],
              ["未保存", info.dirty ? "是" : "否"],
            ]);
          })
          .catch((err) => {
            if (!modal.isOpen()) return;
            loading.textContent = errorText(err);
          });
      },
      footer: (footerEl, modal) => {
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-cf-btn-primary";
        ok.textContent = "关闭";
        ok.addEventListener("click", () => modal.close());
        footerEl.appendChild(ok);
      },
    });
  };

  const openDeckSaveAs = () => {
    const modal = openModal("另存为", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-cf-hint";
        loading.textContent = "正在准备…";
        bodyEl.appendChild(loading);
        void docMeta().then(({ name }) => {
          if (!modal.isOpen()) return;
          loading.remove();
          const originalExt = extOf(name) === ".deckcraft" ? ".deckcraft" : ".pptx";
          const input = makeInput(
            `${stemOf(name, "演示文稿")}-副本${originalExt}`,
          );
          const hint = ownerDoc.createElement("div");
          hint.className = "o-cf-hint";
          hint.textContent = "将保存一份副本到工作区（不改变当前打开的文件）。";
          const err = ownerDoc.createElement("div");
          err.className = "o-cf-error";
          err.style.display = "none";
          bodyEl.append(makeField("文件名", input), hint, err);
          input.focus();
          input.select();
          const submit = async () => {
            err.style.display = "none";
            const isDeckcraft = input.value.trim().toLowerCase().endsWith(".deckcraft");
            let fileName = sanitizeFileName(
              input.value,
              isDeckcraft ? ".deckcraft" : ".pptx",
            );
            if (!extOf(fileName)) {
              fileName += isDeckcraft ? ".deckcraft" : ".pptx";
            }
            try {
              const res = (await exec("file.saveBytes", {
                format: isDeckcraft ? "deckcraft" : "pptx",
              })) as { data?: string; base64?: string } | null;
              const base64 = res?.data || res?.base64;
              if (!base64) throw new Error("无法生成文件数据");
              const stored = await saveCopy(fileName, base64ToBytes(base64));
              modal.close();
              closeRibbonRef.current();
              showToast(
                stored === "workspace"
                  ? `已保存副本 ${fileName} 到工作区`
                  : `已下载 ${fileName}`,
              );
            } catch (errValue) {
              err.textContent = errorText(errValue);
              err.style.display = "";
            }
          };
          modal.setSubmit(submit);
          input.addEventListener("keydown", (event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              modal.submit();
            }
          });
        });
      },
      footer: (footerEl, modal) => {
        appendFooterButtons(footerEl, modal, "保存", () => modal.submit());
      },
    });
  };

  const openDeckNew = () => {
    runCommand(async () => {
      if (!(await confirmDirty())) return;
      await exec("file.new", { blank: true });
      closeRibbonRef.current();
      showToast("已新建空白演示文稿");
    });
  };

  const openDeckOpen = () => {
    runCommand(async () => {
      if (!(await confirmDirty())) return;
      pickLocalFile(".pptx,.potx,.ppsx,.deckcraft,.txt,.md,.rtf", async (name, data) => {
        await exec("file.openBytes", { name, data });
        closeRibbonRef.current();
        showToast(`已打开 ${name}`);
      });
    });
  };

  const openDeckOptions = () => {
    runCommand(async () => {
      closeRibbonRef.current();
      await exec("app.preferences", {});
    });
  };

  const openDeckExport = () => {
    runCommand(async () => {
      closeRibbonRef.current();
      await exec("app.exportDialog", {});
    });
  };

  const openGridInfo = () => {
    const modal = openModal("信息", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-cf-hint";
        loading.textContent = "正在读取工作簿信息…";
        bodyEl.appendChild(loading);
        void Promise.all([
          exec("document.inspect", {}).catch(() => null),
          exec("file.properties", {}).catch(() => null),
        ]).then(([inspectRaw, propsRaw]) => {
          if (!modal.isOpen()) return;
          loading.remove();
          const inspect = (inspectRaw || {}) as Record<string, unknown>;
          const props = (propsRaw || {}) as Record<string, unknown>;
          const sheetsRaw = inspect.sheets;
          const sheets = Array.isArray(sheetsRaw)
            ? sheetsRaw
                .map((item) =>
                  typeof item === "string"
                    ? item
                    : String(
                        (item as { name?: unknown } | null)?.name ??
                          (item as { title?: unknown } | null)?.title ??
                          "",
                      ),
                )
                .filter(Boolean)
            : [];
          const activeSheetRaw = inspect.activeSheet;
          const activeSheet =
            typeof activeSheetRaw === "string"
              ? activeSheetRaw
              : typeof activeSheetRaw === "number"
                ? sheets[activeSheetRaw] || ""
                : String(
                    (activeSheetRaw as { name?: unknown } | null)?.name ?? "",
                  );
          const activeCellRaw = inspect.activeCell;
          const activeCell =
            typeof activeCellRaw === "string"
              ? activeCellRaw
              : String(
                  (activeCellRaw as { address?: unknown } | null)?.address ??
                    activeCellRaw ??
                    "",
                );
          infoRows(bodyEl, [
            [
              "文件名",
              String(inspect.path || inspect.title || props.title || "—"),
            ],
            ["工作表", sheets.length ? `${sheets.length} 个：${sheets.join("、")}` : "—"],
            ["当前工作表", activeSheet || "—"],
            ["当前单元格", activeCell || "—"],
            ["计算模式", String(inspect.calcMode || "—")],
            ["主题", String(inspect.theme || "—")],
            ["标题", String(props.title || "—")],
            ["作者", String(props.author || "—")],
            ["公司", String(props.company || "—")],
            ["主题描述", String(props.subject || "—")],
          ]);
        });
      },
      footer: (footerEl, modal) => {
        const ok = ownerDoc.createElement("button");
        ok.type = "button";
        ok.className = "o-cf-btn-primary";
        ok.textContent = "关闭";
        ok.addEventListener("click", () => modal.close());
        footerEl.appendChild(ok);
      },
    });
  };

  const openGridSaveAs = () => {
    const modal = openModal("另存为", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-cf-hint";
        loading.textContent = "正在准备…";
        bodyEl.appendChild(loading);
        void docMeta().then(({ name }) => {
          if (!modal.isOpen()) return;
          loading.remove();
          const input = makeInput(`${stemOf(name, "工作簿")}-副本.xlsx`);
          const hint = ownerDoc.createElement("div");
          hint.className = "o-cf-hint";
          hint.textContent = "将保存一份副本到工作区（不改变当前打开的文件）。";
          const err = ownerDoc.createElement("div");
          err.className = "o-cf-error";
          err.style.display = "none";
          bodyEl.append(makeField("文件名", input), hint, err);
          input.focus();
          input.select();
          const submit = async () => {
            err.style.display = "none";
            let fileName = sanitizeFileName(input.value, ".xlsx");
            if (extOf(fileName) !== ".xlsx") {
              fileName = `${fileName.replace(/\.[^.]*$/, "")}.xlsx`;
            }
            try {
              const res = (await exec("file.saveBytes", {
                format: "xlsx",
              })) as { base64?: string; data?: string } | null;
              const base64 = res?.base64 || res?.data;
              if (!base64) throw new Error("无法生成工作簿数据");
              const stored = await saveCopy(fileName, base64ToBytes(base64));
              modal.close();
              closeRibbonRef.current();
              showToast(
                stored === "workspace"
                  ? `已保存副本 ${fileName} 到工作区`
                  : `已下载 ${fileName}`,
              );
            } catch (errValue) {
              err.textContent = errorText(errValue);
              err.style.display = "";
            }
          };
          modal.setSubmit(submit);
          input.addEventListener("keydown", (event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              modal.submit();
            }
          });
        });
      },
      footer: (footerEl, modal) => {
        appendFooterButtons(footerEl, modal, "保存", () => modal.submit());
      },
    });
  };

  const openGridNew = () => {
    runCommand(async () => {
      if (!(await confirmDirty())) return;
      await exec("file.new", {});
      closeRibbonRef.current();
      showToast("已新建空白工作簿");
    });
  };

  const openGridOpen = () => {
    runCommand(async () => {
      if (!(await confirmDirty())) return;
      pickLocalFile(
        ".xlsx,.xlsm,.xls,.xlsb,.ods,.csv,.tsv,.json,.txt",
        async (name, base64) => {
          await exec("file.open", { name, base64 });
          closeRibbonRef.current();
          showToast(`已打开 ${name}`);
        },
      );
    });
  };

  const openGridOptions = () => {
    const modal = openModal("选项", {
      body: (bodyEl) => {
        const loading = ownerDoc.createElement("div");
        loading.className = "o-cf-hint";
        loading.textContent = "正在读取选项…";
        bodyEl.appendChild(loading);
        void exec("file.options", {})
          .catch(() => null)
          .then((raw) => {
            if (!modal.isOpen()) return;
            loading.remove();
            const options = (raw || {}) as {
              calculation?: { mode?: string };
            };
            const currentMode =
              options.calculation?.mode === "manual"
                ? "manual"
                : options.calculation?.mode === "automaticExceptTables"
                  ? "automaticExceptTables"
                  : "automatic";
            const select = ownerDoc.createElement("select");
            select.className = "o-cf-input";
            for (const [value, label] of [
              ["automatic", "自动计算"],
              ["automaticExceptTables", "除模拟运算表外自动计算"],
              ["manual", "手动计算"],
            ]) {
              const option = ownerDoc.createElement("option");
              option.value = value;
              option.textContent = label;
              if (value === currentMode) option.selected = true;
              select.appendChild(option);
            }
            const languageHint = ownerDoc.createElement("div");
            languageHint.className = "o-cf-hint";
            languageHint.textContent = "界面语言：中文";
            const err = ownerDoc.createElement("div");
            err.className = "o-cf-error";
            err.style.display = "none";
            bodyEl.append(makeField("计算模式", select), languageHint, err);
            const submit = async () => {
              err.style.display = "none";
              try {
                if (select.value !== currentMode) {
                  await exec("formulas.calculationOptions", {
                    mode: select.value,
                  });
                }
                modal.close();
                showToast("已保存设置");
              } catch (errValue) {
                err.textContent = errorText(errValue);
                err.style.display = "";
              }
            };
            modal.setSubmit(submit);
          });
      },
      footer: (footerEl, modal) => {
        appendFooterButtons(footerEl, modal, "保存", () => modal.submit());
      },
    });
  };

  const openGridExport = () => {
    runCommand(async () => {
      const win = iframe.contentWindow as unknown as HostSaveWindow | null;
      const bound = typeof win?.__octopCraftSave === "function";
      await exec("file.exportPdf", {});
      closeRibbonRef.current();
      showToast(bound ? "已导出 PDF 到工作区" : "已导出 PDF");
    });
  };

  const closeDocument = () => {
    runCommand(async () => {
      if (!(await confirmDirty())) return;
      await exec("file.close", {});
      closeRibbonRef.current();
      showToast(craft === "deckcraft" ? "已关闭演示文稿" : "已关闭工作簿");
    });
  };

  const saveDocument = () => {
    runCommand(async () => {
      await exec("file.save", {});
      closeRibbonRef.current();
      showToast("已保存");
    });
  };

  const printDocument = () => {
    runCommand(async () => {
      await exec(craft === "deckcraft" ? "app.print" : "file.print", {});
      closeRibbonRef.current();
    });
  };

  const commandDefs: Record<
    string,
    { label: string; icon: string; title: string; onClick: () => void }
  > =
    craft === "deckcraft"
      ? {
          new: { label: "新建", icon: "new", title: "新建空白演示文稿", onClick: openDeckNew },
          open: { label: "打开", icon: "open", title: "打开本地演示文稿", onClick: openDeckOpen },
          info: { label: "信息", icon: "info", title: "演示文稿信息", onClick: openDeckInfo },
          save: { label: "保存", icon: "save", title: "保存到工作区", onClick: saveDocument },
          saveAs: { label: "另存为", icon: "saveAs", title: "保存副本", onClick: openDeckSaveAs },
          print: { label: "打印", icon: "print", title: "打印", onClick: printDocument },
          export: { label: "导出", icon: "export", title: "导出 PDF / 图片", onClick: openDeckExport },
          close: { label: "关闭", icon: "close", title: "关闭演示文稿", onClick: closeDocument },
          options: { label: "选项", icon: "options", title: "偏好设置", onClick: openDeckOptions },
        }
      : {
          new: { label: "新建", icon: "new", title: "新建空白工作簿", onClick: openGridNew },
          open: { label: "打开", icon: "open", title: "打开本地工作簿", onClick: openGridOpen },
          info: { label: "信息", icon: "info", title: "工作簿信息", onClick: openGridInfo },
          save: { label: "保存", icon: "save", title: "保存到工作区", onClick: saveDocument },
          saveAs: { label: "另存为", icon: "saveAs", title: "保存副本", onClick: openGridSaveAs },
          print: { label: "打印", icon: "print", title: "打印", onClick: printDocument },
          export: { label: "导出", icon: "export", title: "导出 PDF", onClick: openGridExport },
          close: { label: "关闭", icon: "close", title: "关闭工作簿", onClick: closeDocument },
          options: { label: "选项", icon: "options", title: "选项", onClick: openGridOptions },
        };

  const groupDefs: Array<{ label: string; large: string[]; stack: string[] }> = [
    { label: "文件操作", large: ["new"], stack: ["open", "save", "saveAs"] },
    { label: "文档", large: ["info"], stack: ["close"] },
    { label: "输出", large: ["print", "export"], stack: [] },
    { label: "设置", large: ["options"], stack: [] },
  ];

  // ---- panel + tabs ------------------------------------------------------
  const panel = ownerDoc.createElement("div");
  panel.setAttribute("data-octop-cf-panel", "1");
  panel.setAttribute("role", "toolbar");
  panel.setAttribute("aria-label", "文件");
  const tabbar = ownerDoc.createElement("div");
  tabbar.setAttribute("data-octop-cf-tabbar", "1");
  tabbar.setAttribute("role", "tablist");
  const ribbonBody = ownerDoc.createElement("div");
  ribbonBody.setAttribute("data-octop-cf-body", "1");
  panel.appendChild(tabbar);
  panel.appendChild(ribbonBody);
  root.appendChild(panel);

  let open = false;

  const closeRibbon = () => {
    if (!open) return;
    open = false;
    closeModal();
    root.setAttribute("data-open", "0");
  };
  closeRibbonRef.current = closeRibbon;

  const makeCommandButton = (id: string, large: boolean): HTMLButtonElement => {
    const def = commandDefs[id];
    const btn = ownerDoc.createElement("button");
    btn.type = "button";
    btn.className = `o-cf-btn ${large ? "o-cf-btn-large" : "o-cf-btn-small"}`;
    btn.setAttribute("data-cf-command", id);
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

  const renderBody = () => {
    ribbonBody.textContent = "";
    groupDefs.forEach((groupDef, index) => {
      if (index > 0) {
        const divider = ownerDoc.createElement("div");
        divider.setAttribute("data-octop-cf-divider", "1");
        ribbonBody.appendChild(divider);
      }
      const group = ownerDoc.createElement("div");
      group.setAttribute("data-octop-cf-group", groupDef.label);
      const content = ownerDoc.createElement("div");
      content.setAttribute("data-octop-cf-group-content", "1");
      for (const id of groupDef.large) {
        content.appendChild(makeCommandButton(id, true));
      }
      if (groupDef.stack.length > 0) {
        const stack = ownerDoc.createElement("div");
        stack.setAttribute("data-octop-cf-group-stack", "1");
        for (const id of groupDef.stack) {
          stack.appendChild(makeCommandButton(id, false));
        }
        content.appendChild(stack);
      }
      const label = ownerDoc.createElement("div");
      label.setAttribute("data-octop-cf-group-label", "1");
      label.textContent = groupDef.label;
      group.append(content, label);
      ribbonBody.appendChild(group);
    });
  };

  const renderTabs = () => {
    tabbar.textContent = "";
    for (const tab of TABS[craft]) {
      const btn = ownerDoc.createElement("button");
      btn.type = "button";
      btn.setAttribute("data-octop-cf-tab", tab.id);
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", tab.id === "File" ? "true" : "false");
      btn.setAttribute("data-active", tab.id === "File" ? "1" : "0");
      btn.textContent = tab.label;
      btn.title = tab.label;
      btn.addEventListener("click", () => {
        if (tab.id === "File") return;
        closeRibbon();
        void exec(craft === "deckcraft" ? "view.tab" : "ui.ribbonTab", {
          tab: tab.id,
        }).catch((err) => showToast(errorText(err), true));
      });
      tabbar.appendChild(btn);
    }
  };

  renderTabs();
  renderBody();

  // ---- open / close + File tab interception ------------------------------
  const openRibbon = () => {
    if (open) return;
    open = true;
    applyTheme();
    root.setAttribute("data-open", "1");
    closeNativeBackstage();
  };

  const canvas =
    ownerDoc.querySelector<HTMLCanvasElement>(
      craft === "deckcraft" ? "canvas#deckcraft_canvas" : "canvas#gridcraft_canvas",
    ) || ownerDoc.querySelector<HTMLCanvasElement>("canvas");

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
    return x >= 7 && x <= 58 && y >= 28 && y <= 62;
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
    if ((event.type === "pointerdown" || event.type === "mousedown") && !open) {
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

  // Self-check: if the native Backstage opens anyway (Alt+F, different layout,
  // etc.), close it and show the ribbon instead.
  let lastNativeClose = 0;
  const schedule = scheduleWordcraftTask({
    key: `craft-file-ribbon-${craft}`,
    everyMs: 300,
    hiddenEveryMs: 1500,
    fn: () => {
      const next = getDark();
      const current = root.getAttribute("data-octop-cf-theme");
      if ((next ? "dark" : "light") !== current) applyTheme();
      const api = getApi();
      if (!api?.uiInspect) return;
      void withTimeout(api.uiInspect({}), 800).then((res) => {
        if (!res) return;
        if (res.backstage) {
          if (!open) openRibbon();
          const now = Date.now();
          if (now - lastNativeClose > 500) {
            lastNativeClose = now;
            closeNativeBackstage();
          }
        }
        if (craft === "deckcraft") {
          const qat = res.ui?.qat;
          if (
            Array.isArray(qat) &&
            qat.some((item) => item?.id === "app.home")
          ) {
            void exec("app.qat", { remove: "app.home" }).catch(() => {});
          }
        }
      });
    },
  });

  return {
    cleanup: () => {
      schedule();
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
      try {
        root.remove();
      } catch {
        /* iframe gone */
      }
    },
    openRibbon,
    isOpen: () => open,
  };
}
