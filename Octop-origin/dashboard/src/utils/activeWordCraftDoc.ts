/**
 * The workspace document currently open in a WordCraft editor (dock / workspace).
 *
 * Chat turns read this store to send ``office_document`` so the agent knows to
 * write requested document content into the open .docx instead of only replying.
 */

import { useSyncExternalStore } from "react";

export interface ActiveWordCraftDoc {
  agentId: string;
  /** Workspace-relative path with a leading '/', e.g. "/office-test.docx". */
  path: string;
  name: string;
}

export interface WordCraftSelection {
  text: string;
  anchor?: unknown;
  focus?: unknown;
}

export type WordCraftSelectionReader = () => Promise<WordCraftSelection | null>;

let activeDoc: ActiveWordCraftDoc | null = null;
let selectionReader: { agentId: string; read: WordCraftSelectionReader } | null =
  null;
const listeners = new Set<() => void>();

interface OfficeBridgeHost {
  __octopActiveWordCraftDoc?: ActiveWordCraftDoc | null;
  __octopActiveWordCraftSelectionReader?: {
    agentId: string;
    read: WordCraftSelectionReader;
  } | null;
}

/** Expose the active document/reader on `window` so the embedded chat iframe (same origin) can read it. */
function exposeBridgeState(): void {
  try {
    const host = window as unknown as OfficeBridgeHost;
    host.__octopActiveWordCraftDoc = activeDoc;
    host.__octopActiveWordCraftSelectionReader = selectionReader;
  } catch {
    /* ignore */
  }
}

function parentOfficeBridge(): OfficeBridgeHost | null {
  try {
    if (window.parent && window.parent !== window) {
      return window.parent as unknown as OfficeBridgeHost;
    }
  } catch {
    /* cross-origin parent */
  }
  return null;
}

function emit(): void {
  for (const listener of listeners) listener();
}

export function getActiveWordCraftDoc(): ActiveWordCraftDoc | null {
  if (activeDoc) return activeDoc;
  const parent = parentOfficeBridge();
  return parent?.__octopActiveWordCraftDoc ?? null;
}

export function setActiveWordCraftDoc(doc: ActiveWordCraftDoc | null): void {
  if (
    activeDoc?.agentId === doc?.agentId &&
    activeDoc?.path === doc?.path &&
    activeDoc?.name === doc?.name
  ) {
    exposeBridgeState();
    return;
  }
  activeDoc = doc;
  exposeBridgeState();
  emit();
}

export function clearActiveWordCraftDoc(agentId: string, path: string): void {
  if (activeDoc && activeDoc.agentId === agentId && activeDoc.path === path) {
    activeDoc = null;
    exposeBridgeState();
    emit();
  }
}

/** Register the mounted WordCraft editor's selection reader (`window.wordcraft.docInspect`). */
export function setActiveWordCraftSelectionReader(
  agentId: string,
  read: WordCraftSelectionReader,
): void {
  selectionReader = { agentId, read };
  exposeBridgeState();
}

export function clearActiveWordCraftSelectionReader(
  agentId: string,
  read: WordCraftSelectionReader,
): void {
  if (
    selectionReader &&
    selectionReader.agentId === agentId &&
    selectionReader.read === read
  ) {
    selectionReader = null;
    exposeBridgeState();
  }
}

/**
 * Read the current WordCraft selection (if any) with a hard timeout.
 *
 * WordCraft answers `docInspect` only while it renders frames; a hidden tab
 * would wait up to its own 30s timeout, so cap it here and treat as no
 * selection. The inner promise's rejection is swallowed.
 */
export async function readActiveWordCraftSelection(
  agentId: string,
  timeoutMs = 1500,
): Promise<WordCraftSelection | null> {
  const local =
    selectionReader && selectionReader.agentId === agentId
      ? selectionReader
      : null;
  const parentReader =
    parentOfficeBridge()?.__octopActiveWordCraftSelectionReader;
  const reader =
    local ??
    (parentReader && parentReader.agentId === agentId ? parentReader : null);
  if (!reader) return null;
  const pending = reader.read().catch(() => null);
  const timeout = new Promise<null>((resolve) => {
    window.setTimeout(() => resolve(null), timeoutMs);
  });
  const result = await Promise.race([pending, timeout]);
  if (!result || typeof result.text !== "string") return null;
  const text = result.text.trim();
  if (!text) return null;
  return {
    text,
    ...(result.anchor !== undefined ? { anchor: result.anchor } : {}),
    ...(result.focus !== undefined ? { focus: result.focus } : {}),
  };
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useActiveWordCraftDoc(): ActiveWordCraftDoc | null {
  return useSyncExternalStore(
    subscribe,
    getActiveWordCraftDoc,
    () => null,
  );
}
