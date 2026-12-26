/**
 * Account-scoped memory.
 *
 * Memory belongs to the signed-in account, not to an expert: every expert
 * reads and writes the caller's own store. The panels still carry an id
 * around, so they use this sentinel to mean "the account's memory" — it
 * selects nothing on the wire, the backend resolves the store from the
 * session.
 */
export const ACCOUNT_MEMORY_ID = "current-user";

/** Whether this id means the account's own memory rather than an expert's. */
export function isAccountScope(agentId?: string | null): boolean {
  return agentId === ACCOUNT_MEMORY_ID;
}
