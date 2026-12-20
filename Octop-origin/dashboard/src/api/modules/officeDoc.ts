import { request } from "../request";

export async function createUntitledDocument(
  agentId: string,
  path: string,
): Promise<{ ok: boolean; kind: string; path: string; sha256: string }> {
  return request<{ ok: boolean; kind: string; path: string; sha256: string }>(
    `/office/document/new?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`,
    { method: "POST" },
  );
}

export async function createUntitledWordDocument(
  agentId: string,
  path: string,
): Promise<{ ok: boolean; kind: string; path: string; sha256: string }> {
  return request<{ ok: boolean; kind: string; path: string; sha256: string }>(
    `/office/word/new?agent_id=${encodeURIComponent(agentId)}&path=${encodeURIComponent(path)}`,
    { method: "POST" },
  );
}
