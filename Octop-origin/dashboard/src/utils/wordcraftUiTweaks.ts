/**
 * Canvas UI tweaks injected into the same-origin WordCraft iframe.
 *
 * WordCraft draws its whole UI on a canvas. Its preferences can hide the
 * Developer / Citations / Help tabs and the Discord entries (see
 * wordcraftBootstrap.ts), but a few hard-coded controls remain (the Share
 * button, the Home "Paragraph Tools" group and the Backstage "About" row).
 * This helper overlays colour-matched DOM masks over those exact regions and
 * tracks the active tab / Backstage state through `window.wordcraft.uiInspect`.
 */

import { installWordCraftFileRibbon } from "./wordcraftFileRibbon";

const COLORS = {
  light: { tab: "#f0f0f0", body: "#f9f9f9", side: "#3b5bdb" },
  dark: { tab: "#1f1f1f", body: "#2c2c2c", side: "#3b5bdb" },
} as const;

interface InspectResult {
  ui?: { tab?: unknown; backstage?: unknown };
}

interface WordCraftApi {
  uiInspect?: (params: Record<string, unknown>) => Promise<InspectResult>;
}

function makeMask(
  doc: Document,
  key: string,
  position: {
    left?: string;
    right?: string;
    top?: string;
    bottom?: string;
    width: string;
    height: string;
  },
): HTMLDivElement {
  const el = doc.createElement("div");
  el.setAttribute("data-octop-wc-mask", key);
  el.style.position = "absolute";
  el.style.left = position.left ?? "auto";
  el.style.right = position.right ?? "auto";
  el.style.top = position.top ?? "auto";
  el.style.bottom = position.bottom ?? "auto";
  el.style.width = position.width;
  el.style.height = position.height;
  el.style.pointerEvents = "auto";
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

  // Top-right Share button in the ribbon trailing strip (local coordinates; iframe is full page).
  const share = makeMask(ownerDoc, "share", {
    right: "0",
    top: "30px",
    width: "64px",
    height: "34px",
  });
  // Top-right title bar: command search box and user avatar.
  const titleSearch = makeMask(ownerDoc, "title-search", {
    right: "46px",
    top: "2px",
    width: "198px",
    height: "26px",
  });
  const titleUser = makeMask(ownerDoc, "title-user", {
    right: "12px",
    top: "2px",
    width: "32px",
    height: "26px",
  });
  // Home tab "Paragraph Tools" group.
  const paragraph = makeMask(ownerDoc, "paragraph-tools", {
    left: "772px",
    top: "60px",
    width: "100px",
    height: "100px",
  });
  // Backstage left menu footer "About" row.
  const about = makeMask(ownerDoc, "about", {
    left: "0",
    bottom: "0",
    width: "206px",
    height: "56px",
  });
  overlay.appendChild(share);
  overlay.appendChild(titleSearch);
  overlay.appendChild(titleUser);
  overlay.appendChild(paragraph);
  overlay.appendChild(about);
  ownerDoc.body.appendChild(overlay);

  // Replace WordCraft's full-page Backstage with an in-place File ribbon.
  const fileRibbonCleanup = installWordCraftFileRibbon(iframe, ownerDoc, getDark);

  let activeTab = "Home";
  let backstage = false;
  let dark = getDark();

  const applyColors = () => {
    const palette = dark ? COLORS.dark : COLORS.light;
    share.style.background = palette.tab;
    titleSearch.style.background = palette.tab;
    titleUser.style.background = palette.tab;
    paragraph.style.background = palette.body;
    about.style.background = palette.side;
  };
  const applyVisibility = () => {
    const chromeVisible = backstage ? "none" : "block";
    share.style.display = chromeVisible;
    titleSearch.style.display = chromeVisible;
    titleUser.style.display = chromeVisible;
    paragraph.style.display =
      !backstage && activeTab === "Home" ? "block" : "none";
    about.style.display = backstage ? "block" : "none";
  };
  applyColors();
  applyVisibility();

  let busy = false;
  const poll = async () => {
    if (busy) return;
    const nextDark = getDark();
    if (nextDark !== dark) {
      dark = nextDark;
      applyColors();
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
      const nextBackstage = !!result.ui.backstage;
      if (nextTab !== activeTab || nextBackstage !== backstage) {
        activeTab = nextTab;
        backstage = nextBackstage;
        applyVisibility();
      }
    } catch {
      /* transient when the app is reloading */
    } finally {
      busy = false;
    }
  };

  const timer = window.setInterval(poll, 400);

  return () => {
    window.clearInterval(timer);
    try {
      fileRibbonCleanup();
      overlay.remove();
    } catch {
      /* iframe already gone */
    }
  };
}
