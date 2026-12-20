/**
 * ArtCraft web editors (WordCraft / DeckCraft / GridCraft / PdfCraft) shared
 * helpers: static-build availability probe, light/dark theme sync through each
 * app's `window.<app>.execute` control API, and the DeckCraft CJK font seed.
 */

import { publicUrl } from "./publicUrl";

export type CraftApp = "wordcraft" | "deckcraft" | "gridcraft" | "pdfcraft";

export const CRAFT_LABELS: Record<CraftApp, string> = {
  wordcraft: "WordCraft",
  deckcraft: "DeckCraft",
  gridcraft: "GridCraft",
  pdfcraft: "PdfCraft",
};

export const CRAFT_FETCH_HINTS: Record<CraftApp, string> = {
  wordcraft:
    "scripts/fetch-wordcraft-web.sh（生成 wordcraft-web 目录，放到服务端数据目录 OCTOP_HOME/wordcraft-web）",
  deckcraft:
    "scripts/fetch-craft-web.sh deckcraft（生成 deckcraft-web 目录，放到 OCTOP_HOME/deckcraft-web）",
  gridcraft:
    "scripts/fetch-craft-web.sh gridcraft（生成 gridcraft-web 目录，放到 OCTOP_HOME/gridcraft-web）",
  pdfcraft:
    "scripts/fetch-craft-web.sh pdfcraft（生成 pdfcraft-web 目录，放到 OCTOP_HOME/pdfcraft-web）",
};

const availability = new Map<CraftApp, Promise<boolean>>();

/** Whether the server actually serves the app's static WASM build. */
export function checkCraftAvailable(
  app: CraftApp,
  force = false,
): Promise<boolean> {
  if (!force && availability.has(app)) return availability.get(app)!;
  const probe = fetch(publicUrl(`${app}/index.html`), { cache: "no-store" })
    .then((res) => res.ok)
    .catch(() => false);
  availability.set(app, probe);
  return probe;
}

interface CraftControlApi {
  execute?: (
    command: string,
    params?: Record<string, unknown>,
  ) => Promise<unknown>;
}

function craftApi(win: Window | null | undefined, craft: CraftApp): CraftControlApi | null {
  try {
    const api = (win as unknown as Record<string, unknown> | null | undefined)?.[craft];
    return api && typeof api === "object" ? (api as CraftControlApi) : null;
  } catch {
    return null;
  }
}

/** Whether the app's control API is ready inside the iframe window. */
export function isCraftApiReady(
  win: Window | null | undefined,
  craft: CraftApp,
): boolean {
  const api = craftApi(win, craft);
  return typeof api?.execute === "function";
}

/**
 * Push the host's resolved light/dark mode into an embedded ArtCraft app.
 * Returns false while the app's control API is not ready yet.
 */
export function applyCraftTheme(
  win: Window | null | undefined,
  craft: CraftApp,
  dark: boolean,
): boolean {
  const api = craftApi(win, craft);
  if (typeof api?.execute !== "function") return false;
  if (craft === "pdfcraft") {
    // PdfCraft follows the system color scheme through its persisted config
    // (`theme = "system"`, patched by prepareCraftStorage). Its web control
    // channel doesn't answer theme commands reliably.
    return true;
  }
  try {
    let pending: Promise<unknown> | unknown;
    if (craft === "wordcraft") {
      pending = api.execute("ui.theme", { value: dark ? "dark" : "light" });
    } else if (craft === "deckcraft") {
      pending = api.execute("view.dark", { on: dark });
    } else {
      pending = api.execute("view.darkMode", { on: dark });
    }
    void Promise.resolve(pending).catch(() => {});
    return true;
  } catch {
    return false;
  }
}

let deckFontDataPromise: Promise<string | null> | null = null;

async function loadDeckFontBase64(): Promise<string | null> {
  if (deckFontDataPromise) return deckFontDataPromise;
  deckFontDataPromise = (async () => {
    try {
      const res = await fetch(publicUrl("deckcraft/fonts/NotoSansSC-VF.ttf"));
      if (!res.ok) return null;
      const bytes = new Uint8Array(await res.arrayBuffer());
      let binary = "";
      const chunk = 0x8000;
      for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
      }
      return btoa(binary);
    } catch {
      return null;
    }
  })();
  return deckFontDataPromise;
}

/**
 * DeckCraft's web build ships no CJK font; register Noto Sans SC through its
 * `font.add` command (session-scoped) so Chinese text renders instead of tofu.
 * Returns false while the app's control API is not ready yet.
 */
export async function seedDeckCraftFont(
  win: Window | null | undefined,
): Promise<boolean> {
  const api = craftApi(win, "deckcraft");
  if (typeof api?.execute !== "function") return false;
  const data = await loadDeckFontBase64();
  if (!data) return true;
  try {
    await api.execute("font.add", { data });
  } catch {
    /* leave default fonts */
  }
  return true;
}

/**
 * One-shot per-session app setup once the control API is available:
 *  - DeckCraft: remove the Home button from the Quick Access Toolbar.
 *  - GridCraft: switch the interface language to Chinese.
 */
export async function applyCraftSetup(
  win: Window | null | undefined,
  craft: CraftApp,
): Promise<void> {
  const api = craftApi(win, craft);
  if (typeof api?.execute !== "function") return;
  try {
    if (craft === "deckcraft") {
      try {
        await api.execute("app.qat", { remove: "app.home" });
      } catch {
        /* old builds */
      }
      try {
        await api.execute("app.language", { language: "zh-hans" });
      } catch {
        /* builds without the zh-hans catalog stay English */
      }
    } else if (craft === "gridcraft") {
      try {
        const raw = win?.localStorage?.getItem("gridcraft.ui");
        const lang = raw
          ? (JSON.parse(raw) as { language?: string }).language
          : "";
        if (lang !== "zh") {
          await api.execute("app.language.set", { language: "zh" });
        }
      } catch {
        await api.execute("app.language.set", { language: "zh" });
      }
    }
  } catch {
    /* best-effort setup */
  }
}

/** Pre-seed persisted app prefs before the iframe mounts (same-origin storage). */
export function prepareCraftStorage(craft: CraftApp, dark = false): void {
  try {
    if (craft === "gridcraft") {
      const raw = localStorage.getItem("gridcraft.ui");
      if (!raw) return;
      const parsed = JSON.parse(raw) as Record<string, unknown>;
      if (parsed.language !== "zh") {
        parsed.language = "zh";
        localStorage.setItem("gridcraft.ui", JSON.stringify(parsed));
      }
      return;
    }
    if (craft === "pdfcraft") {
      const key = "pdfcraft/config.toml";
      const raw = localStorage.getItem(key);
      const mode = dark ? "dark" : "light";
      if (!raw) {
        // First visit: PdfCraft will merge this into its defaults. Match the
        // host's resolved appearance instead of relying on PdfCraft's own
        // prefers-color-scheme detection (which can disagree with the host).
        localStorage.setItem(
          key,
          `schema_version = 1\n\n[layout]\ntheme = "${mode}"\n`,
        );
        return;
      }
      const patched = raw.replace(
        /^theme\s*=\s*".*"$/m,
        `theme = "${mode}"`,
      );
      if (patched !== raw) localStorage.setItem(key, patched);
    }
  } catch {
    /* ignore malformed prefs */
  }
}
