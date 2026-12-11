import { soloExperts, type SharedExpertAccess } from "./sharedExpert";
import { isTeamAgent } from "./teamAgent";

/**
 * Which expert the personalization page was last editing. Kept beside the
 * page's own tab memory (``octop:personalization:tab``) so a team picked in
 * the conversation cannot reset it.
 */
const REMEMBERED_EXPERT_KEY = "octop:personalization:expert";

export interface ExpertScopeAgent extends SharedExpertAccess {
  agent_id: string;
  kind?: string;
}

/**
 * Resolve the expert an expert-only page edits.
 *
 * A team is a conversation host, not something you configure: skills, tools,
 * plugins and subagents all hang off one expert. The global current agent is
 * shared with the chat — which selects a team — so it must not decide this
 * page's scope on its own, or picking a team in the chat would leave these
 * pages empty ("当前是团队…请选择专家").
 *
 * Order: the global agent when it is a real expert (so the page still follows
 * the expert you are working with), else the expert this page last edited,
 * else the first expert the user can reach.
 */
export function resolveExpertScopeId(
  agents: ExpertScopeAgent[],
  globalAgentId: string | null | undefined,
  rememberedAgentId: string | null | undefined = null,
): string | null {
  const usable = (id: string | null | undefined): string | null =>
    id && agents.some((agent) => agent.agent_id === id && !isTeamAgent(agent))
      ? id
      : null;
  return (
    usable(globalAgentId) ??
    usable(rememberedAgentId) ??
    soloExperts(agents)[0]?.agent_id ??
    null
  );
}

/** The expert the personalization page last edited, if any. */
export function readRememberedExpertId(): string | null {
  try {
    return window.localStorage.getItem(REMEMBERED_EXPERT_KEY);
  } catch {
    return null;
  }
}

/** Remember the expert the personalization page edited. */
export function writeRememberedExpertId(agentId: string): void {
  try {
    window.localStorage.setItem(REMEMBERED_EXPERT_KEY, agentId);
  } catch {
    // Storage unavailable (private mode): the page still works, it just
    // falls back to the first usable expert next time.
  }
}
