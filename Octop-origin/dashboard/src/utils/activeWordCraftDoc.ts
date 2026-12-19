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

let activeDoc: ActiveWordCraftDoc | null = null;
const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of listeners) listener();
}

export function getActiveWordCraftDoc(): ActiveWordCraftDoc | null {
  return activeDoc;
}

export function setActiveWordCraftDoc(doc: ActiveWordCraftDoc | null): void {
  if (
    activeDoc?.agentId === doc?.agentId &&
    activeDoc?.path === doc?.path &&
    activeDoc?.name === doc?.name
  ) {
    return;
  }
  activeDoc = doc;
  emit();
}

export function clearActiveWordCraftDoc(agentId: string, path: string): void {
  if (activeDoc && activeDoc.agentId === agentId && activeDoc.path === path) {
    activeDoc = null;
    emit();
  }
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
