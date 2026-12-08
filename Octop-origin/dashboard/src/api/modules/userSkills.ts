import { request } from "../request";

/**
 * User-level skill library (「我的技能」 real storage: users/<uid>/skills).
 * Skills live outside any expert; every expert mounts its owner's library
 * at runtime, so create / import / install always target this library.
 */

export interface UserSkillSummary {
  slug: string;
  name: string;
  description: string;
  enabled: boolean;
  kind: "workspace";
  emoji?: string;
  icon_url?: string;
  corrupt?: boolean;
  /** Origin: user-authored, market-installed or installed from the plaza. */
  source?: "user" | "market" | "published";
}

export interface UserSkillDetail extends UserSkillSummary {
  frontmatter: Record<string, unknown>;
  body: string;
  raw: string;
}

export interface UserSkillFilePart {
  /** Path relative to the skill root (``SKILL.md`` or nested assets). */
  path: string;
  /** base64 payload. */
  content_base64: string;
}

export interface PublishUserSkillBody {
  name?: string;
  description?: string;
  icon_url?: string;
}

const enc = encodeURIComponent;

export const userSkillsApi = {
  list: () => request<UserSkillSummary[]>("/users/me/skills"),

  detail: (slug: string) =>
    request<UserSkillDetail>(`/users/me/skills/${enc(slug)}`),

  create: (
    body: {
      name: string;
      content?: string;
      files?: UserSkillFilePart[];
      overwrite?: boolean;
    },
  ) =>
    request<UserSkillSummary>("/users/me/skills", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  update: (
    slug: string,
    body: { content?: string; files?: UserSkillFilePart[] },
  ) =>
    request<UserSkillSummary>(`/users/me/skills/${enc(slug)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),

  delete: (slug: string) =>
    request<void>(`/users/me/skills/${enc(slug)}`, { method: "DELETE" }),

  enable: (slug: string) =>
    request<{ slug: string; enabled: boolean }>(
      `/users/me/skills/${enc(slug)}/enable`,
      { method: "POST" },
    ),

  disable: (slug: string) =>
    request<{ slug: string; enabled: boolean }>(
      `/users/me/skills/${enc(slug)}/disable`,
      { method: "POST" },
    ),

  importFromUrl: (body: {
    bundle_url: string;
    enable?: boolean;
    overwrite?: boolean;
    version?: string;
  }) =>
    request<UserSkillSummary>("/users/me/skills/import", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  installMarketSkill: (body: {
    skill_name: string;
    enable?: boolean;
    overwrite?: boolean;
    display_name?: string;
    icon_url?: string;
    label?: Record<string, string>;
    summary?: Record<string, string>;
  }) =>
    request<UserSkillSummary>("/users/me/skills/hub/install", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  publish: (slug: string, body: PublishUserSkillBody = {}) =>
    request<{ id: string; slug: string; name: string }>(
      `/users/me/skills/${enc(slug)}/publish`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  exportZip: (slugs: string[]) =>
    request<Blob>("/users/me/skills/export", {
      method: "POST",
      body: JSON.stringify({ slugs }),
    }),
};
