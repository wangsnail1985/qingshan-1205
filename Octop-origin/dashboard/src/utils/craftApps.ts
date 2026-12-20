/**
 * ArtCraft web editors (WordCraft / DeckCraft / GridCraft / PdfCraft) shared
 * helpers: static-build availability probe with a cached per-app promise.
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
