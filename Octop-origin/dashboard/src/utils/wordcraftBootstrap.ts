/**
 * One-time WordCraft web bootstrapping before its iframe starts:
 *
 * 1. Seed WordCraft's preferences (`wordcraft/config.toml` in localStorage): hide
 *    the Discord buttons and the Developer / Citations / Help ribbon tabs by default,
 *    and skip the start screen so the standalone Office page opens a blank document.
 *    Applied once (flagged) so a user's later Customize Ribbon choices survive.
 * 2. Store the bundled open-source Noto Sans SC font in WordCraft's font store
 *    (IndexedDB `wordcraft` → `fonts`), which the app loads at startup. Without a
 *    CJK face, WordCraft web draws Chinese document text as empty boxes.
 */

import { publicUrl } from "./publicUrl";

const CFG_KEY = "wordcraft/config.toml";
const PREF_FLAG = "octop.office.wc-prefs.v2";
const FONT_KEY = "NotoSansSC-VF.ttf";
const FONT_PATH = "wordcraft/fonts/NotoSansSC-VF.ttf";

const RIBBON_TABS = [
  "Home",
  "Insert",
  "Draw",
  "Design",
  "Layout",
  "References",
  "Mailings",
  "Review",
  "View",
  "Developer",
  "Citations",
  "Help",
] as const;

const HIDDEN_RIBBON_TABS = new Set(["Developer", "Citations", "Help"]);

function ribbonBlock(): string {
  const lines: string[] = ["[ribbon]"];
  for (const tab of RIBBON_TABS) {
    lines.push("[[ribbon.tabs]]", `name = "${tab}"`);
    if (HIDDEN_RIBBON_TABS.has(tab)) lines.push("hidden = true");
  }
  return lines.join("\n") + "\n";
}

function minimalConfig(): string {
  return `schema_version = 1\nshowDiscord = false\nstartScreen = false\n${ribbonBlock()}`;
}

function patchBoolSetting(cfg: string, key: string, value: boolean): string {
  const line = `${key} = ${value}`;
  const pattern = new RegExp(`^${key}\\s*=.*$`, "m");
  if (pattern.test(cfg)) return cfg.replace(pattern, line);
  const firstTable = cfg.search(/^\[/m);
  const insert = `${line}\n`;
  return firstTable >= 0
    ? cfg.slice(0, firstTable) + insert + cfg.slice(firstTable)
    : `${cfg}${cfg.endsWith("\n") ? "" : "\n"}${insert}`;
}

function patchConfig(raw: string): string {
  if (!raw.trim()) return minimalConfig();
  let cfg = raw;

  // Discord buttons (title bar pill + backstage community link).
  cfg = patchBoolSetting(cfg, "showDiscord", false);
  // Skip the WordCraft start/backstage screen so opening Office lands on a
  // blank document directly (the hosted editor still opens its workspace file).
  cfg = patchBoolSetting(cfg, "startScreen", false);

  // Ribbon layout: hide Developer / Citations / Help tabs.
  const lines = cfg.split("\n");
  const ribbonStart = lines.findIndex((line) => line.trim() === "[ribbon]");
  const ribbonLines = ribbonBlock().replace(/\n$/, "").split("\n");
  if (ribbonStart >= 0) {
    let end = lines.length;
    for (let i = ribbonStart + 1; i < lines.length; i += 1) {
      const trimmed = lines[i].trim();
      if (trimmed.startsWith("[") && !trimmed.startsWith("[[ribbon.tabs]]")) {
        end = i;
        break;
      }
    }
    lines.splice(ribbonStart, end - ribbonStart, ...ribbonLines);
    cfg = lines.join("\n");
    if (!cfg.endsWith("\n")) cfg += "\n";
  } else {
    cfg = `${cfg}${cfg.endsWith("\n") ? "" : "\n"}${ribbonBlock()}`;
  }
  return cfg;
}

function seedPrefs(): void {
  try {
    if (localStorage.getItem(PREF_FLAG)) return;
    const raw = localStorage.getItem(CFG_KEY) || "";
    localStorage.setItem(CFG_KEY, patchConfig(raw));
    localStorage.setItem(PREF_FLAG, "1");
  } catch {
    /* storage unavailable: leave WordCraft defaults */
  }
}

function openFontDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open("wordcraft", 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("fonts")) {
        db.createObjectStore("fonts");
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
    req.onblocked = () => reject(new Error("IndexedDB blocked"));
  });
}

async function seedCjkFont(): Promise<void> {
  if (typeof indexedDB === "undefined") return;
  const db = await openFontDb();
  try {
    const existing = await new Promise<unknown>((resolve, reject) => {
      const tx = db.transaction("fonts", "readonly");
      const req = tx.objectStore("fonts").get(FONT_KEY);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    if (existing) return;
    const res = await fetch(publicUrl(FONT_PATH));
    if (!res.ok) {
      console.warn(`WordCraft CJK font not available: ${res.status}`);
      return;
    }
    const bytes = new Uint8Array(await res.arrayBuffer());
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("fonts", "readwrite");
      tx.objectStore("fonts").put(bytes, FONT_KEY);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

let bootstrapPromise: Promise<void> | null = null;

/** Seed prefs + CJK font once per page before the WordCraft iframe loads. */
export function ensureWordCraftBootstrap(): Promise<void> {
  if (bootstrapPromise) return bootstrapPromise;
  bootstrapPromise = (async () => {
    seedPrefs();
    try {
      await seedCjkFont();
    } catch (err) {
      console.warn("WordCraft CJK font seed failed", err);
    }
  })();
  return bootstrapPromise;
}

let availabilityPromise: Promise<boolean> | null = null;

/**
 * Whether the server actually serves the WordCraft static build.
 *
 * `vendor/wordcraft-web/` is not committed, so a deployment without the
 * resource step returns 404 and the iframe would render a bare JSON error.
 * Callers gate the iframe behind this check and show a setup hint instead
 * (issue list §2.6). Cached; pass `force` to re-probe (retry button).
 */
export function checkWordCraftAvailable(force = false): Promise<boolean> {
  if (availabilityPromise && !force) return availabilityPromise;
  availabilityPromise = fetch(publicUrl("wordcraft/index.html"), {
    cache: "no-store",
  })
    .then((res) => res.ok)
    .catch(() => false);
  return availabilityPromise;
}
