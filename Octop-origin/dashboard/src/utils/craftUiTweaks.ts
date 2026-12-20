/**
 * Canvas UI tweaks for the embedded ArtCraft apps (DeckCraft / GridCraft /
 * PdfCraft):
 *
 *  - DeckCraft / GridCraft: installs the custom File ribbon (replacing the
 *    native left-navigation Backstage).
 *  - GridCraft / PdfCraft: overlays small click-blocking masks over the Home
 *    button, PdfCraft's Discord button and the Help menu (About) so those
 *    entries are hidden and unreachable, matching the WordCraft UI cleanup.
 *  - PdfCraft standalone (no workspace file): also masks the welcome screen's
 *    "join ArtCraft community" Discord banner.
 */

import { installCraftFileRibbon } from "./craftFileRibbon";
import { scheduleWordcraftTask } from "./wordcraftScheduler";

export type TweakCraft = "deckcraft" | "gridcraft" | "pdfcraft";

export interface CraftUiTweakOptions {
  /** True for /office/pdf (no workspace file): welcome screen is showing. */
  pdfStandalone?: boolean;
}

interface MaskSpec {
  key: string;
  style: Record<string, string>;
  color: "topbar" | "pdfbody" | "gridtop";
  minimumWidth?: number;
}

export function installCraftUiTweaks(
  iframe: HTMLIFrameElement,
  craft: TweakCraft,
  getDark: () => boolean,
  _options: CraftUiTweakOptions = {},
): () => void {
  const noop = (): void => {};
  let doc: Document | null = null;
  try {
    doc = iframe.contentDocument;
  } catch {
    return noop;
  }
  if (!doc || !doc.body) return noop;
  const ownerDoc = doc;

  const existing = ownerDoc.querySelector("[data-octop-craft-ui-overlay]");
  if (existing) existing.remove();

  const ribbon =
    craft === "deckcraft" || craft === "gridcraft"
      ? installCraftFileRibbon(iframe, craft, ownerDoc, getDark)
      : null;

  const overlay = ownerDoc.createElement("div");
  overlay.setAttribute("data-octop-craft-ui-overlay", "1");
  overlay.style.position = "fixed";
  overlay.style.inset = "0";
  overlay.style.pointerEvents = "none";
  overlay.style.zIndex = "2147483005";
  ownerDoc.body.appendChild(overlay);

  const masks: Array<{ el: HTMLDivElement; spec: MaskSpec }> = [];
  const addMask = (spec: MaskSpec) => {
    const el = ownerDoc.createElement("div");
    el.setAttribute("data-octop-craft-mask", spec.key);
    el.style.position = "absolute";
    el.style.pointerEvents = "auto";
    el.style.cursor = "default";
    el.style.zIndex = "2147483006";
    el.style.boxSizing = "border-box";
    for (const [key, value] of Object.entries(spec.style)) {
      el.style.setProperty(key, value);
    }
    el.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      event.stopPropagation();
    });
    overlay.appendChild(el);
    masks.push({ el, spec });
  };

  if (craft === "gridcraft") {
    // Home button in the title bar (left of Save).
    addMask({
      key: "home",
      color: "gridtop",
      style: { left: "106px", top: "2px", width: "30px", height: "30px" },
    });
  }

  if (craft === "pdfcraft") {
    // Top-bar Home button.
    addMask({
      key: "home",
      color: "topbar",
      style: { left: "10px", top: "4px", width: "38px", height: "34px" },
    });
    // Top-bar Discord pill (right-anchored, left of the info/settings icons).
    addMask({
      key: "discord",
      color: "topbar",
      style: { right: "116px", top: "4px", width: "142px", height: "34px" },
    });
    // "帮助(H)" menu, which contains the About item (shortcuts/updates too).
    addMask({
      key: "help-menu",
      color: "topbar",
      minimumWidth: 760,
      style: { left: "350px", top: "36px", width: "54px", height: "32px" },
    });
  }

  // PdfCraft's persisted config forces `theme = "system"`, so its chrome follows
  // the OS color scheme even when the host app has an explicit light preference.
  // GridCraft, by contrast, is driven by the host's resolved mode.
  const systemDark = (): boolean => {
    try {
      return window.matchMedia("(prefers-color-scheme: dark)").matches;
    } catch {
      return getDark();
    }
  };

  const maskColor = (color: MaskSpec["color"]): string => {
    if (color === "gridtop") return getDark() ? "#262626" : "#f3f3f3";
    const dark = systemDark();
    if (color === "pdfbody") return dark ? "#19191c" : "#ffffff";
    return dark ? "#26262a" : "#ffffff";
  };

  const updateMasks = () => {
    const width = (() => {
      try {
        return iframe.contentWindow?.innerWidth || 0;
      } catch {
        return 0;
      }
    })();
    for (const { el, spec } of masks) {
      const visible =
        !spec.minimumWidth || width === 0 || width >= spec.minimumWidth;
      el.style.display = visible ? "block" : "none";
      el.style.background = maskColor(spec.color);
    }
  };
  updateMasks();

  // Swallow events aimed at a mask before the app's canvas handlers see them.
  const blockMaskEvent = (event: Event) => {
    const target = event.target as Element | null;
    if (
      target &&
      typeof target.closest === "function" &&
      target.closest("[data-octop-craft-mask]")
    ) {
      event.preventDefault();
      event.stopPropagation();
      event.stopImmediatePropagation();
    }
  };
  for (const type of [
    "pointerdown",
    "mousedown",
    "pointerup",
    "mouseup",
    "click",
    "dblclick",
  ]) {
    ownerDoc.addEventListener(type, blockMaskEvent, true);
  }

  let unschedule: (() => void) | null = null;
  if (masks.length > 0) {
    unschedule = scheduleWordcraftTask({
      key: `craft-ui-masks-${craft}`,
      everyMs: 800,
      hiddenEveryMs: 2500,
      fn: updateMasks,
    });
  }

  return () => {
    unschedule?.();
    ribbon?.cleanup();
    for (const type of [
      "pointerdown",
      "mousedown",
      "pointerup",
      "mouseup",
      "click",
      "dblclick",
    ]) {
      ownerDoc.removeEventListener(type, blockMaskEvent, true);
    }
    try {
      overlay.remove();
    } catch {
      /* iframe gone */
    }
  };
}
