/**
 * Map workspace documents to their AI-assisted editor ("AI辅助编辑"):
 * Word → WordCraft, PPT → DeckCraft, Excel → GridCraft, PDF → PdfCraft.
 */

import { getDocKind } from "./docKind";

export type AiEditApp = "wordcraft" | "deckcraft" | "gridcraft" | "pdfcraft";

const APP_ROUTES: Record<AiEditApp, string> = {
  wordcraft: "/office/word",
  deckcraft: "/office/deck",
  gridcraft: "/office/grid",
  pdfcraft: "/office/pdf",
};

export function getAiEditApp(path: string): AiEditApp | null {
  const kind = getDocKind(path);
  if (!kind) return null;
  switch (kind) {
    case "word":
    case "doc":
      return "wordcraft";
    case "pptx":
    case "ppt":
      return "deckcraft";
    case "excel":
      return "gridcraft";
    case "pdf":
      return "pdfcraft";
    default:
      return null;
  }
}

/** Route for the AI-assisted editor matching ``path``'s type, or ``null``. */
export function getAiEditRoute(path: string): string | null {
  const app = getAiEditApp(path);
  return app ? APP_ROUTES[app] : null;
}

export function buildAiEditPath(
  route: string,
  agentId: string,
  filePath: string,
): string {
  return `${route}?agent=${encodeURIComponent(agentId)}&file=${encodeURIComponent(
    filePath,
  )}`;
}
