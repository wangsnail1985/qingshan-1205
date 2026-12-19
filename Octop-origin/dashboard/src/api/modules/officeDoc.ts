/**
 * Office suite (DeckCraft / GridCraft / PdfCraft) document API.
 *
 * Mirrors the WordCraft host flow for the other three document kinds: read a
 * workspace document's inspect payload, save manual edits back through the
 * shared op pipeline (sha256 conflict detection + automatic snapshots).
 */

import { request } from "../request";

export interface SuiteSlide {
  slide: number;
  title: string;
  body: string[];
  notes: string;
}

export interface SuiteSheet {
  name: string;
  rows: unknown[][];
  maxRow: number;
  maxCol: number;
}

export type SuiteInspect =
  | {
      kind: "deck";
      path: string;
      sha256: string;
      slides: SuiteSlide[];
      count: number;
    }
  | {
      kind: "grid";
      path: string;
      sha256: string;
      active: string | null;
      sheets: SuiteSheet[];
    }
  | {
      kind: "pdf";
      path: string;
      sha256: string;
      pages: number;
      text: string;
      truncated: boolean;
    };

export async function inspectSuiteDocument(
  agentId: string,
  path: string,
): Promise<SuiteInspect> {
  return request<SuiteInspect>(
    `/office/document?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`,
  );
}

export async function saveSuiteDocument(
  agentId: string,
  path: string,
  ops: Array<Record<string, unknown>>,
  expectedSha256: string,
): Promise<{ ok: boolean; applied: number; sha256: string }> {
  return request<{ ok: boolean; applied: number; sha256: string }>(
    `/office/document?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`,
    {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ops, expected_sha256: expectedSha256 }),
  });
}
