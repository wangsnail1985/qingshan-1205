/**
 * Routes of the account memory workspace.
 *
 * Mirrors the upstream v1.0.3 memory paths, minus the two areas that have no
 * account-level meaning here: the MCP terminal access (it binds an expert to
 * a shared memory space) and the instance-wide default settings (that is a
 * global default, not an account's memory).
 */
export const memoryPaths = {
  overview: "/personalization/memory/overview",
  library: "/personalization/memory/library",
  episodes: "/personalization/memory/settings/care/episodes",
  conversations: "/personalization/memory/conversations",
  care: "/personalization/memory/settings/care",
  settings: "/personalization/memory/settings",
} as const;

export type MemoryArea = keyof typeof memoryPaths;

/** Links the older single-page memory UI used; they keep working. */
export const legacyCarePaths = {
  libraryEpisodes: "/personalization/memory/library/episodes",
  care: "/personalization/memory/care",
  proactive: "/personalization/memory/proactive",
  episodes: "/personalization/memory/episodes",
} as const;
