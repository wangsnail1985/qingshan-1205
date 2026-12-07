/** Shared install destination for skill market / URL import UI. */

export type SkillInstallTarget =
  | { type: "agent"; agentId: string }
  | { type: "browse" };

export function skillHubRankingsPath(target: SkillInstallTarget): string {
  if (target.type === "browse") {
    return `/skills/hub/rankings?type=all`;
  }
  return `/agents/${target.agentId}/skills/hub/rankings?type=all`;
}

export function skillHubSearchPath(
  target: SkillInstallTarget,
  query: string,
  limit = 50,
): string {
  const q = encodeURIComponent(query);
  if (target.type === "browse") {
    return `/skills/hub/search?q=${q}&limit=${limit}`;
  }
  return `/agents/${target.agentId}/skills/hub/search?q=${q}&limit=${limit}`;
}

export function skillHubInstallPath(target: SkillInstallTarget): string {
  if (target.type === "browse") {
    throw new Error("SkillHub browse target cannot install");
  }
  return `/agents/${target.agentId}/skills/hub/install`;
}

export function skillListPath(target: SkillInstallTarget): string {
  if (target.type === "browse") {
    throw new Error("SkillHub browse target has no installed list");
  }
  return `/agents/${target.agentId}/skills`;
}
