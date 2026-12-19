/**
 * Canvas UI tweaks injected into the same-origin WordCraft iframe.
 *
 * WordCraft draws its whole UI on a canvas. Its preferences can hide the
 * Developer / Citations / Help tabs and the Discord entries (see
 * wordcraftBootstrap.ts), but a few hard-coded controls remain (the Share
 * button, the Home "Paragraph Tools" group and the Backstage "About" row).
 * This helper overlays DOM masks over those regions and tracks the active
 * tab / Backstage state through `window.wordcraft.uiInspect`.
 *
 * Robustness rules (issue list §2.1 / §2.2 — replacing the old fixed-pixel,
 * fixed-colour masks that could cover unrelated controls):
 *  - Masks are **visual only** (`pointer-events: none`), so a misplaced mask
 *    can never block a real control.
 *  - Masks deactivate when the canvas is narrower than their verified layout
 *    regime: WordCraft re-flows its ribbon below ~1100px, where the fixed
 *    offsets are no longer trustworthy.
 *  - Mask colours are **sampled from WordCraft's own rendering** (canvas
 *    screenshot) instead of guessing from the host theme, so a theme mismatch
 *    shows a colour-matched patch rather than a bright rectangle.
 */

import { scheduleWordcraftTask } from "./wordcraftScheduler";
import { installWordCraftFileRibbon } from "./wordcraftFileRibbon";

/** Fallback colours, only used until the first screenshot sample succeeds. */
const FALLBACK_COLORS = {
  light: { tab: "#f0f0f0", body: "#f9f9f9", side: "#3b5bdb" },
  dark: { tab: "#1f1f1f", body: "#2c2c2c", side: "#3b5bdb" },
} as const;

/**
 * Canvas widths below which each mask's verified layout no longer holds
 * (WordCraft re-flows its title bar / ribbon as the window narrows). Beyond
 * the threshold the mask is hidden — showing the control is better than
 * covering the wrong one.
 */
const MIN_WIDTH = {
  share: 0, // right-anchored; tracks any width
  titleSearch: 1000, // title bar "gives way" and shrinks the search box
  titleUser: 0, // right-anchored
  paragraphTools: 1150, // ribbon groups re-flow left below this
} as const;

interface InspectResult {
  ui?: { tab?: unknown; backstage?: unknown; theme?: unknown };
  canvasRect?: number[];
  dirty?: boolean;
}

interface WordCraftApi {
  uiInspect?: (params: Record<string, unknown>) => Promise<InspectResult>;
  screenshot?: (
    params: Record<string, unknown>,
  ) => Promise<{ data?: string } | null>;
  execute?: (
    command: string,
    params?: Record<string, unknown>,
  ) => Promise<unknown>;
}

function makeMask(doc: Document, key: string): HTMLDivElement {
  const el = doc.createElement("div");
  el.setAttribute("data-octop-wc-mask", key);
  el.style.position = "absolute";
  el.style.pointerEvents = "none"; // visual only — never block real controls
  el.style.zIndex = "2147483000";
  return el;
}

/**
 * Install the masks on a loaded WordCraft iframe. Returns a cleanup function.
 */
export function installWordCraftUiTweaks(
  iframe: HTMLIFrameElement,
  getDark: () => boolean,
): () => void {
  let doc: Document | null = null;
  try {
    doc = iframe.contentDocument;
  } catch {
    return () => {};
  }
  if (!doc || !doc.body) return () => {};

  const ownerDoc = doc;
  const existing = ownerDoc.querySelector("[data-octop-wc-overlay]");
  if (existing) existing.remove();

  const overlay = ownerDoc.createElement("div");
  overlay.setAttribute("data-octop-wc-overlay", "1");
  overlay.style.position = "absolute";
  overlay.style.inset = "0";
  overlay.style.pointerEvents = "none";
  overlay.style.zIndex = "2147483000";

  // Top-right Share button in the ribbon trailing strip (local coordinates).
  const share = makeMask(ownerDoc, "share");
  share.style.right = "0";
  share.style.top = "30px";
  share.style.width = "64px";
  share.style.height = "34px";
  // Top-right title bar: command search box and user avatar.
  const titleSearch = makeMask(ownerDoc, "title-search");
  titleSearch.style.right = "46px";
  titleSearch.style.top = "2px";
  titleSearch.style.width = "198px";
  titleSearch.style.height = "26px";
  const titleUser = makeMask(ownerDoc, "title-user");
  titleUser.style.right = "12px";
  titleUser.style.top = "2px";
  titleUser.style.width = "32px";
  titleUser.style.height = "26px";
  // Home tab "Paragraph Tools" group.
  const paragraph = makeMask(ownerDoc, "paragraph-tools");
  paragraph.style.left = "772px";
  paragraph.style.top = "60px";
  paragraph.style.width = "100px";
  paragraph.style.height = "100px";
  // Backstage left menu footer "About" row (backstage is full-page, no reflow).
  const about = makeMask(ownerDoc, "about");
  about.style.left = "0";
  about.style.bottom = "0";
  about.style.width = "206px";
  about.style.height = "56px";
  overlay.append(share, titleSearch, titleUser, paragraph, about);
  ownerDoc.body.appendChild(overlay);

  // Replace WordCraft's full-page Backstage with an in-place File ribbon.
  const fileRibbon = installWordCraftFileRibbon(iframe, ownerDoc, getDark);

  let activeTab = "Home";
  let backstage = false;
  let dark = getDark();
  let canvasWidth = 0;
  let wcTheme = "";
  /** Which mask colour set is currently applied (avoid redundant sampling). */
  let sampledFor = "";

  const applyFallbackColors = () => {
    const palette = dark ? FALLBACK_COLORS.dark : FALLBACK_COLORS.light;
    share.style.background = palette.tab;
    titleSearch.style.background = palette.tab;
    titleUser.style.background = palette.tab;
    paragraph.style.background = palette.body;
    about.style.background = palette.side;
  };

  /**
   * Sample the live canvas under each visible mask and paint the mask with the
   * actual background colour (issue §2.2). Falls back to the static palette
   * until the first successful sample.
   */
  const sampleColors = async () => {
    const api = (
      iframe.contentWindow as unknown as { wordcraft?: WordCraftApi } | null
    )?.wordcraft;
    if (!api?.screenshot) {
      applyFallbackColors();
      return;
    }
    try {
      const shot = await Promise.race([
        api.screenshot({}),
        new Promise<null>((resolve) =>
          window.setTimeout(() => resolve(null), 1500),
        ),
      ]);
      const data = shot?.data;
      if (!data) {
        applyFallbackColors();
        return;
      }
      const image = new Image();
      image.src = `data:image/png;base64,${data}`;
      await image.decode();
      const sampler = ownerDoc.createElement("canvas");
      sampler.width = image.naturalWidth;
      sampler.height = image.naturalHeight;
      const ctx = sampler.getContext("2d");
      if (!ctx || !sampler.width || !sampler.height) {
        applyFallbackColors();
        return;
      }
      ctx.drawImage(image, 0, 0);
      // The screenshot is canvas pixel space; the DOM rects are CSS space.
      // Map via the ratio between them (canvasRect[2] is the logical width).
      const logicalWidth = canvasWidth || image.naturalWidth;
      const ratio = sampler.width / logicalWidth;
      // A pure-background sample can grab an icon/glyph pixel; probe points
      // just OUTSIDE the mask (gap between controls = real background) in a
      // mask-specific order, then an inside run of identical pixels. The order
      // matters: e.g. above `share` sits the empty tab bar, while its left
      // neighbour is another button — sampling the wrong side would return the
      // native control's own colour (the blue Share pill) and paint a blue box.
      type Dir = "left" | "right" | "above" | "below" | "inside";
      const stableAt = (
        el: HTMLElement,
        dirs: readonly Dir[] = ["left", "right", "above", "below", "inside"],
      ): string | null => {
        const rect = el.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return null;
        const readPx = (cssX: number, cssY: number): string | null => {
          const px = ctx.getImageData(
            Math.min(Math.max(Math.round(cssX * ratio), 0), sampler.width - 1),
            Math.min(Math.max(Math.round(cssY * ratio), 0), sampler.height - 1),
            1,
            1,
          ).data;
          return `rgb(${px[0]}, ${px[1]}, ${px[2]})`;
        };
        const stablePair = (cssX: number, cssY: number, step: number) => {
          const a = readPx(cssX, cssY);
          const b = readPx(cssX + step, cssY);
          return a && a === b ? a : null;
        };
        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        const probe: Record<Dir, [number, number, number]> = {
          left: [rect.left - 10, cy, 3],
          right: [rect.right + 8, cy, 3],
          above: [cx, rect.top - 10, 3],
          below: [cx, rect.bottom + 10, 3],
          inside: [rect.left + 4, cy, 4],
        };
        for (const dir of dirs) {
          const [x, y, step] = probe[dir];
          const color = stablePair(x, y, step);
          if (color) return color;
        }
        return readPx(cx, cy);
      };
      // Reference-point scheme: sample two known-stable background spots and
      // reuse them for every mask of the same surface, instead of probing
      // around each control (neighbouring buttons / 1px seams made per-mask
      // probes unreliable — the Share mask once sampled its own blue pill).
      //  • tab colour  ← gap left of the title-bar search box
      //  • body colour ← gap left of the Home "Paragraph Tools" group
      //  • brand side  ← the About row's own area (Backstage side panel)
      const tabColor = stableAt(titleSearch, ["left", "inside"]);
      const bodyColor = stableAt(paragraph, ["left", "inside"]);
      const sideColor = stableAt(about, ["right", "inside"]);
      let applied = 0;
      const paint = (el: HTMLElement, color: string | null) => {
        if (color) {
          el.style.background = color;
          applied += 1;
        }
      };
      if (!backstage) {
        paint(share, tabColor);
        paint(titleSearch, tabColor);
        paint(titleUser, tabColor);
        if (activeTab === "Home") paint(paragraph, bodyColor);
      } else {
        paint(about, sideColor);
      }
      if (applied === 0) applyFallbackColors();
    } catch {
      applyFallbackColors();
    }
  };

  const applyVisibility = () => {
    const wideEnough = (min: number) => (canvasWidth > 0 && canvasWidth >= min);
    share.style.display =
      !backstage && wideEnough(MIN_WIDTH.share) ? "block" : "none";
    titleSearch.style.display =
      !backstage && wideEnough(MIN_WIDTH.titleSearch) ? "block" : "none";
    titleUser.style.display =
      !backstage && wideEnough(MIN_WIDTH.titleUser) ? "block" : "none";
    paragraph.style.display =
      !backstage && activeTab === "Home" && wideEnough(MIN_WIDTH.paragraphTools)
        ? "block"
        : "none";
    about.style.display = backstage ? "block" : "none";
  };

  applyFallbackColors();
  applyVisibility();

  /** Sample colours when the thing under the masks could have changed. */
  const requestSample = () => {
    const key = `${dark ? "d" : "l"}|${wcTheme}|${activeTab}|${backstage ? "b" : "e"}|${canvasWidth}`;
    if (key === sampledFor) return;
    sampledFor = key;
    void sampleColors();
  };

  let busy = false;
  const poll = async () => {
    if (busy) return;
    const nextDark = getDark();
    if (nextDark !== dark) {
      dark = nextDark;
      requestSample();
    }
    busy = true;
    try {
      const win = iframe.contentWindow as unknown as
        | { wordcraft?: WordCraftApi }
        | null;
      const api = win?.wordcraft;
      if (!api?.uiInspect) return;
      const result = await Promise.race([
        api.uiInspect({}),
        new Promise<null>((resolve) => window.setTimeout(() => resolve(null), 700)),
      ]);
      if (!result?.ui) return;
      const nextTab =
        typeof result.ui.tab === "string" && result.ui.tab
          ? result.ui.tab
          : "Home";
      let nextBackstage = !!result.ui.backstage;
      const nextWidth = Array.isArray(result.canvasRect)
        ? Math.round(Number(result.canvasRect[2]) || 0)
        : 0;
      const nextTheme =
        typeof result.ui.theme === "string" ? result.ui.theme : "";
      // §2.3 self-check: however the native Backstage got opened (a missed
      // click interception, Alt+F, …), convert it to our File ribbon so the
      // user never lands on the full-page blue menu.
      if (nextBackstage && !fileRibbon.isOpen() && api.execute) {
        void api
          .execute("ui.backstage", { value: false })
          .catch(() => {});
        fileRibbon.openRibbon();
      }
      const changed =
        nextTab !== activeTab ||
        nextBackstage !== backstage ||
        nextWidth !== canvasWidth ||
        nextTheme !== wcTheme;
      if (fileRibbon.isOpen()) {
        // Our ribbon replaced the native Backstage.
        nextBackstage = false;
      }
      if (changed) {
        activeTab = nextTab;
        backstage = nextBackstage;
        canvasWidth = nextWidth;
        wcTheme = nextTheme;
        applyVisibility();
        requestSample();
      }
    } catch {
      /* transient when the app is reloading */
    } finally {
      busy = false;
    }
  };

  const unschedule = scheduleWordcraftTask({
    key: "wc-ui-tweaks",
    everyMs: 400,
    hiddenEveryMs: 2000,
    fn: poll,
  });
  requestSample();

  return () => {
    unschedule();
    try {
      fileRibbon.cleanup();
      overlay.remove();
    } catch {
      /* iframe already gone */
    }
  };
}
