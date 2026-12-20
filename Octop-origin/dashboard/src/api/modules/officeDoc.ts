/**
 * Office suite (DeckCraft / GridCraft / PdfCraft) document API.
 *
 * Mirrors the WordCraft host flow for the other three document kinds: list /
 * create workspace documents, read a document's inspect payload, save manual
 * edits back through the shared op pipeline (sha256 conflict detection +
 * automatic snapshots).
 */

import { request } from "../request";

export interface SuiteShape {
  id: number;
  name: string;
  kind: string;
  text: string;
  has_text: boolean;
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface SuiteSlide {
  slide: number;
  title: string;
  body: string[];
  notes: string;
  shapes: SuiteShape[];
}

export interface SuiteCellStyle {
  bold?: boolean;
  italic?: boolean;
  align?: "left" | "center" | "right";
  fill?: string;
  color?: string;
  numberFormat?: string;
}

export interface SuiteSheet {
  name: string;
  rows: unknown[][];
  maxRow: number;
  maxCol: number;
  styles?: Record<string, SuiteCellStyle>;
}

export interface SuitePdfPageDetail {
  page: number;
  width: number;
  height: number;
  rotation: number;
}

export type SuiteInspect =
  | {
      kind: "deck";
      path: string;
      sha256: string;
      slides: SuiteSlide[];
      count: number;
      width: number;
      height: number;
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
      pageDetails?: SuitePdfPageDetail[];
    };

export interface SuiteFileEntry {
  path: string;
  name: string;
  size?: number;
  modified_at?: string;
}

export async function listSuiteDocuments(
  agentId: string,
  kind: "deck" | "grid" | "pdf",
): Promise<{ kind: string; files: SuiteFileEntry[] }> {
  return request<{ kind: string; files: SuiteFileEntry[] }>(
    `/office/documents?agent_id=${encodeURIComponent(agentId)}&kind=${encodeURIComponent(kind)}`,
  );
}

export async function createSuiteDocument(
  agentId: string,
  path: string,
): Promise<{ ok: boolean; kind: string; path: string; sha256: string }> {
  return request<{ ok: boolean; kind: string; path: string; sha256: string }>(
    `/office/document/new?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`,
    { method: "POST" },
  );
}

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
    },
  );
}
