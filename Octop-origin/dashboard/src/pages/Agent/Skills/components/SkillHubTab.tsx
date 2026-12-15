// dashboard/src/pages/Agent/Skills/components/SkillHubTab.tsx
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { Button, Input, Modal, Spin, Tag, Tooltip } from "antd";
import { message } from "@/utils/antdMessage";

import {
  ArrowDownWideNarrow,
  CircleCheck,
  Download,
  RefreshCw,
  Search,
  Users,
  Zap,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { request } from "../../../../api/request";
import { userSkillsApi } from "../../../../api/modules/userSkills";
import {
  publishedSkillsApi,
  type PublishedSkill,
} from "../../../../api/modules/publishedSkills";
import PublishedSkillCard from "./PublishedSkillCard";
import { apiErrorMessage } from "../../../../utils/apiError";
import { SkillHubDetailDrawer } from "./SkillHubDetailDrawer";
import type { SkillHubSkill } from "./SkillHubDetailDrawer";
import { loadRankingsCache, saveRankingsCache } from "./skillHubCache";
import {
  skillHubInstallPath,
  skillHubRankingsPath,
  skillHubSearchPath,
  skillListPath,
  type SkillInstallTarget,
} from "./skillInstallTarget";
import styles from "../index.module.less";

interface SkillHubTabProps {
  /** Install destination: agent workspace or global skill package. */
  target: SkillInstallTarget | null;
  /** Called after a successful install (e.g. refresh package detail). */
  onInstalled?: () => void;
  /** When set, cards pick a skill instead of installing it. */
  onPick?: (skill: SkillHubSkill) => void;
  pickedSlugs?: ReadonlySet<string>;
}

/** 排序方式:latest=按 skill 入库时间(最近上新),installs=按安装数量(下载热榜) */
type SortMode = "latest" | "installs";

interface RankingsResponse {
  rankings?: Record<string, { section?: string; skills?: SkillHubSkill[] }>;
  errors?: Record<string, string>;
}

function requiresApiKey(skill: SkillHubSkill): boolean {
  const v = skill.labels?.["requires_api_key"];
  return v === true || v === "true";
}

function skillDesc(skill: SkillHubSkill): string {
  return skill.description_zh || skill.description || "";
}

function firstText(...values: unknown[]): string {
  for (const value of values) {
    const text = String(value ?? "").trim();
    if (text) return text;
  }
  return "";
}

function localizedPair(
  zh: string,
  en: string,
): { zh?: string; en?: string } | undefined {
  const pair: { zh?: string; en?: string } = {};
  if (zh) pair.zh = zh;
  if (en && en !== zh) pair.en = en;
  return Object.keys(pair).length > 0 ? pair : undefined;
}

export function hubInstallPresentation(skill: SkillHubSkill): {
  label?: { zh?: string; en?: string };
  summary?: { zh?: string; en?: string };
} {
  const raw = skill as SkillHubSkill & Record<string, unknown>;
  return {
    label: localizedPair(
      firstText(raw.display_name_zh, raw.displayName, skill.name),
      firstText(raw.display_name_en, raw.displayNameEn),
    ),
    summary: localizedPair(
      firstText(skill.description_zh, raw.summary_zh, skill.description),
      firstText(raw.description_en, raw.summary_en),
    ),
  };
}

function normalizeHubSkill(raw: Record<string, unknown>): SkillHubSkill {
  const slug = String(raw.slug ?? raw.name ?? "");
  return {
    ...(raw as unknown as SkillHubSkill),
    slug,
    name: String(raw.name ?? raw.display_name_zh ?? raw.display_name ?? slug),
    iconUrl:
      (raw.iconUrl as string | null | undefined) ??
      (raw.icon_url as string | null | undefined) ??
      null,
  };
}

export default function SkillHubTab({
  target,
  onInstalled,
  onPick,
  pickedSlugs,
}: SkillHubTabProps) {
  const { t } = useTranslation();
  const [hubSkills, setHubSkills] = useState<SkillHubSkill[]>([]);
  const [rankings, setRankings] = useState<Record<string, SkillHubSkill[]>>(
    () => loadRankingsCache() ?? {},
  );
  const [sortMode, setSortMode] = useState<SortMode>("latest");
  const [loading, setLoading] = useState(
    () => Object.keys(loadRankingsCache() ?? {}).length === 0,
  );
  const [searching, setSearching] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [searchKeyword, setSearchKeyword] = useState("");
  const [selectedSkill, setSelectedSkill] = useState<SkillHubSkill | null>(
    null,
  );
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [installingSlug, setInstallingSlug] = useState<string | null>(null);
  const [installedSlugs, setInstalledSlugs] = useState<Set<string>>(new Set());
  /** 库内同名技能的来源（user/market/published）：市场覆盖自建技能前需确认。 */
  const [installedSources, setInstalledSources] = useState<Map<string, string>>(
    () => new Map(),
  );
  const [source, setSource] = useState<"hub" | "published">("hub");
  const [publishedSkills, setPublishedSkills] = useState<PublishedSkill[]>([]);
  const [publishedLoading, setPublishedLoading] = useState(false);
  const [installingId, setInstallingId] = useState<string | null>(null);
  const debounceTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const agentId = target?.type === "agent" ? target.agentId : undefined;
  const packageId = target?.type === "package" ? target.packageId : undefined;
  const showSourceSwitch = target?.type === "agent" && !onPick;

  const browseTarget = useMemo<SkillInstallTarget>(() => {
    if (target?.type === "browse") {
      return { type: "browse" };
    }
    if (target?.type === "package" && packageId) {
      return { type: "package", packageId };
    }
    return { type: "agent", agentId: agentId ?? "_" };
  }, [target?.type, agentId, packageId]);

  const installTarget = useMemo<SkillInstallTarget | null>(() => {
    if (target?.type === "package" && packageId) {
      return { type: "package", packageId };
    }
    if (target?.type === "agent" && agentId) {
      return { type: "agent", agentId };
    }
    return null;
  }, [target?.type, agentId, packageId]);

  const fetchRankings = useCallback(
    async (force = false) => {
      if (!force) {
        const cached = loadRankingsCache();
        if (cached && Object.keys(cached).length > 0) {
          setRankings(cached);
          setLoading(false);
          return;
        }
      }
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setLoadError(null);
      try {
        const resp = await request<RankingsResponse>(
          skillHubRankingsPath(browseTarget),
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          const sections = resp?.rankings ?? {};
          const map: Record<string, SkillHubSkill[]> = {};
          for (const key of Object.keys(sections)) {
            map[key] = (sections[key]?.skills ?? []).map((skill) =>
              normalizeHubSkill(skill as unknown as Record<string, unknown>),
            );
          }
          setRankings(map);
          if (Object.keys(resp?.errors ?? {}).length === 0) {
            saveRankingsCache(map);
          }
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setLoadError(
            err instanceof Error
              ? err.message
              : "Failed to load SkillHub rankings",
          );
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    },
    [browseTarget],
  );

  const fetchHubSkills = useCallback(
    async (query: string) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setSearching(true);
      setLoadError(null);
      try {
        const results = await request<Record<string, unknown>[]>(
          skillHubSearchPath(browseTarget, query),
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          setHubSkills((results ?? []).map(normalizeHubSkill));
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setLoadError(
            err instanceof Error ? err.message : "Failed to search SkillHub",
          );
        }
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    },
    [browseTarget],
  );

  useEffect(() => {
    if (debounceTimer.current) clearTimeout(debounceTimer.current);
    if (!searchKeyword) {
      void fetchRankings();
      return;
    }
    debounceTimer.current = setTimeout(() => {
      void fetchHubSkills(searchKeyword.trim());
    }, 350);
    return () => {
      if (debounceTimer.current) clearTimeout(debounceTimer.current);
    };
  }, [searchKeyword, fetchRankings, fetchHubSkills]);

  useEffect(() => {
    if (!installTarget) {
      setInstalledSlugs(new Set());
      setInstalledSources(new Map());
      return;
    }
    let cancelled = false;
    type InstalledRow = { name: string; slug?: string; source?: string };
    // Agent installs land in the user library (users/<uid>/skills), so read
    // that list first: it carries `source` for the overwrite confirmation.
    // Fall back to the agent-scoped list for roles without the skills
    // permission (e.g. skill_market-only) where the library list is 403.
    const primary =
      installTarget.type === "agent"
        ? request<InstalledRow[]>("/users/me/skills")
        : request<InstalledRow[]>(skillListPath(installTarget));
    primary
      .catch(() => {
        if (installTarget.type !== "agent") return [];
        return request<InstalledRow[]>(skillListPath(installTarget)).catch(
          () => [],
        );
      })
      .then((rows) => {
        if (cancelled) return;
        const list = rows ?? [];
        setInstalledSlugs(new Set(list.map((r) => r.slug ?? r.name)));
        setInstalledSources(
          new Map(
            list
              .filter((r) => typeof r.source === "string")
              .map((r) => [r.slug ?? r.name, r.source as string]),
          ),
        );
      })
      .catch(() => {
        // non-critical: installed indicators may be stale
      });
    return () => {
      cancelled = true;
    };
  }, [installTarget]);

  const isInstalled = useCallback(
    (slug: string) => pickedSlugs?.has(slug) || installedSlugs.has(slug),
    [installedSlugs, pickedSlugs],
  );

  const runInstall = useCallback(
    async (skill: SkillHubSkill) => {
      if (!installTarget) return;
      setDrawerOpen(false);
      setInstallingSlug(skill.slug);
      try {
        const presentation = hubInstallPresentation(skill);
        // Agent installs go straight into the user library (skills are a
        // user asset — every expert mounts it at runtime, no fan-out).
        if (installTarget.type === "agent") {
          const created = await userSkillsApi.installMarketSkill({
            skill_name: skill.slug,
            icon_url: skill.iconUrl ?? undefined,
            label: presentation.label,
            summary: presentation.summary,
            overwrite: true,
            enable: true,
          });
          message.success(t("skills.installSuccess"));
          setInstalledSlugs((prev) => new Set([...prev, created.slug]));
          setInstalledSources((prev) => {
            const next = new Map(prev);
            next.set(created.slug, "market");
            return next;
          });
          onInstalled?.();
        } else {
          const body: Record<string, unknown> = {
            skill_name: skill.slug,
            icon_url: skill.iconUrl ?? null,
            label: presentation.label,
            summary: presentation.summary,
            overwrite: true,
          };
          const result = await request<{ installed: boolean; name: string }>(
            skillHubInstallPath(installTarget),
            {
              method: "POST",
              body: JSON.stringify(body),
            },
          );
          if (result?.installed) {
            message.success(t("skills.installSuccess"));
            setInstalledSlugs((prev) => new Set([...prev, skill.slug]));
            onInstalled?.();
          } else {
            message.error(t("skills.installFailed"));
          }
        }
      } catch (err) {
        message.error(apiErrorMessage(err, t("skills.installFailed"), t));
      } finally {
        setInstallingSlug(null);
      }
    },
    [installTarget, onInstalled, t],
  );

  const handleInstall = useCallback(
    (skill: SkillHubSkill) => {
      if (onPick) {
        onPick(skill);
        setDrawerOpen(false);
        return;
      }
      if (installingSlug) return;
      if (!installTarget) {
        message.warning(t("skills.noAgentSelected"));
        return;
      }
      // 库内同名技能是用户自建的：市场覆盖安装会把自建版本替换掉且来源
      // 翻转为 market（失去发布权）——先确认，对齐广场安装的覆盖确认。
      if (
        installTarget.type === "agent" &&
        installedSources.get(skill.slug) === "user"
      ) {
        Modal.confirm({
          title: t("skills.marketOverwriteUserTitle"),
          content: t("skills.marketOverwriteUserContent", {
            name: skill.name || skill.slug,
          }),
          okText: t("skills.reinstall"),
          cancelText: t("common.cancel"),
          onOk: () => void runInstall(skill),
        });
        return;
      }
      void runInstall(skill);
    },
    [installedSources, installingSlug, onPick, installTarget, runInstall, t],
  );

  const fetchPublished = useCallback(async () => {
    setPublishedLoading(true);
    try {
      setPublishedSkills(await publishedSkillsApi.list());
    } catch (err) {
      message.error(apiErrorMessage(err, t("skills.installFailed"), t));
    } finally {
      setPublishedLoading(false);
    }
  }, [t]);

  useEffect(() => {
    if (showSourceSwitch && source === "published") void fetchPublished();
  }, [showSourceSwitch, source, fetchPublished]);

  const doInstallPublished = useCallback(
    async (skill: PublishedSkill, overwrite: boolean) => {
      if (!agentId) return;
      setInstallingId(skill.id);
      try {
        // Plaza installs land in the requester's OWN library (the endpoint
        // ignores target_agent_id now) — no per-expert fan-out.
        const result = await publishedSkillsApi.install(skill.id, {
          target_agent_id: agentId,
          overwrite,
        });
        if (result?.installed) {
          message.success(t("skills.installSuccess"));
          setInstalledSlugs(
            (prev) => new Set([...prev, skill.source_skill_slug]),
          );
          onInstalled?.();
        }
      } catch (err) {
        message.error(apiErrorMessage(err, t("skills.installFailed"), t));
      } finally {
        setInstallingId(null);
      }
    },
    [agentId, onInstalled, t],
  );

  const handleInstallPublished = useCallback(
    (skill: PublishedSkill) => {
      if (!agentId) {
        message.warning(t("skills.noAgentSelected"));
        return;
      }
      if (installedSlugs.has(skill.source_skill_slug)) {
        Modal.confirm({
          title: t("skills.plazaOverwriteTitle"),
          content: t("skills.plazaOverwriteContent"),
          onOk: () => doInstallPublished(skill, true),
        });
        return;
      }
      void doInstallPublished(skill, false);
    },
    [agentId, installedSlugs, doInstallPublished, t],
  );

  const visiblePublishedSkills = useMemo(() => {
    const keyword = searchKeyword.trim().toLowerCase();
    if (!keyword) return publishedSkills;
    return publishedSkills.filter((skill) =>
      [skill.name, skill.description, skill.creator_username ?? ""]
        .join(" ")
        .toLowerCase()
        .includes(keyword),
    );
  }, [publishedSkills, searchKeyword]);

  const displaySkills = useMemo(() => {
    const keyword = searchKeyword.trim().toLowerCase();
    let base: SkillHubSkill[];
    if (!keyword) {
      base = rankings[sortMode === "latest" ? "newest" : "hot"] ?? [];
    } else {
      // 搜索 = 本地榜单逐项过滤 ∪ 远端搜索接口结果,按 slug 去重。
      // 远端搜索的匹配字段与榜单不同,经常漏掉页面上已有的技能;
      // 本地过滤保证「页面可见的技能一定搜得到」,远端补充榜单之外的命中。
      const pool = new Map<string, SkillHubSkill>();
      const hit = (s: SkillHubSkill) =>
        [s.name, s.slug, s.description, s.description_zh]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(keyword);
      for (const list of Object.values(rankings)) {
        for (const s of list) {
          if (hit(s)) pool.set(s.slug, s);
        }
      }
      for (const s of hubSkills) {
        if (!pool.has(s.slug)) pool.set(s.slug, s);
      }
      base = [...pool.values()];
    }
    return base.slice().sort((a, b) => {
      const ai = isInstalled(a.slug) ? 0 : 1;
      const bi = isInstalled(b.slug) ? 0 : 1;
      return ai - bi;
    });
  }, [searchKeyword, hubSkills, rankings, sortMode, isInstalled]);

  const handleCardClick = (skill: SkillHubSkill) => {
    setSelectedSkill(skill);
    setDrawerOpen(true);
  };

  if ((source === "published" ? publishedLoading : loading) && !searchKeyword) {
    return (
      <div
        style={{
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          minHeight: 200,
        }}
      >
        <Spin size="large" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          minHeight: 200,
          gap: 16,
          paddingTop: 48,
        }}
      >
        <div style={{ color: "var(--fn-color-danger, #ff4d4f)" }}>
          {loadError}
        </div>
        <Button
          icon={<RefreshCw size={14} />}
          onClick={() => void fetchRankings(true)}
        >
          {t("common.refresh")}
        </Button>
      </div>
    );
  }

  return (
    <div className={styles.skillHubContainer}>
      <div className={styles.skillHubToolbar}>
        {/* 搜索框样式与专家市场一致(Search 前缀+固定宽度) */}
        <Input
          className={styles.skillHubSearch}
          placeholder={t("skills.searchSkillHub")}
          value={searchKeyword}
          onChange={(e) => setSearchKeyword(e.target.value)}
          allowClear
          prefix={<Search size={14} />}
          suffix={searching ? <Spin size="small" /> : undefined}
        />
        {/* 「用户分享」就地切换列表:激活态高亮,再点返回市场榜单 */}
        {showSourceSwitch ? (
          <Button
            icon={<Users size={14} />}
            type="text"
            size="small"
            style={{
              color:
                source === "published"
                  ? "var(--fn-text-brand)"
                  : "var(--fn-text-tertiary)",
              fontWeight: source === "published" ? 600 : 400,
              marginLeft: "auto",
            }}
            onClick={() =>
              setSource((m) => (m === "published" ? "hub" : "published"))
            }
          >
            {t("skills.plazaSourcePublished")}
          </Button>
        ) : null}
        {/* 排序切换:细线图标+当前模式文字,仅市场榜单有排序概念 */}
        {source === "hub" ? (
          <Button
            icon={<ArrowDownWideNarrow size={14} strokeWidth={1.5} />}
            type="text"
            size="small"
            style={{ color: "var(--fn-text-tertiary)" }}
            onClick={() =>
              setSortMode((m) => (m === "latest" ? "installs" : "latest"))
            }
          >
            {sortMode === "latest"
              ? t("skills.sortLabelTime")
              : t("skills.sortLabelInstalls")}
          </Button>
        ) : null}
        <Tooltip title={t("common.refresh")}>
          <Button
            icon={<RefreshCw size={14} />}
            type="text"
            size="small"
            style={{ color: "var(--fn-text-tertiary)" }}
            onClick={() =>
              source === "published"
                ? void fetchPublished()
                : void fetchRankings(true)
            }
          />
        </Tooltip>
      </div>

      {source === "published" ? (
        visiblePublishedSkills.length === 0 ? (
          <div
            style={{
              color: "var(--fn-text-tertiary)",
              textAlign: "center",
              padding: "40px 0",
            }}
          >
            {t("skills.plazaEmpty")}
          </div>
        ) : (
          <div className={styles.hubGrid}>
            {visiblePublishedSkills.map((skill) => (
              <PublishedSkillCard
                key={skill.id}
                skill={skill}
                installed={installedSlugs.has(skill.source_skill_slug)}
                installing={installingId === skill.id}
                onInstall={() => handleInstallPublished(skill)}
              />
            ))}
          </div>
        )
      ) : displaySkills.length === 0 ? (
        <div
          style={{
            color: "var(--fn-text-tertiary)",
            textAlign: "center",
            padding: "40px 0",
          }}
        >
          {t("skills.rankingsEmpty")}
        </div>
      ) : (
        <div className={styles.hubGrid}>
          {displaySkills.map((skill) => (
            <div
              key={skill.slug}
              className={styles.hubCard}
              onClick={() => handleCardClick(skill)}
            >
              <div className={styles.hubCardHeader}>
                {skill.iconUrl ? (
                  <img
                    src={skill.iconUrl}
                    alt=""
                    className={styles.hubCardIcon}
                  />
                ) : (
                  <span className={styles.hubCardIconFallback}>
                    <Zap size={16} fill="currentColor" />
                  </span>
                )}
                <span className={styles.hubCardName}>{skill.name}</span>
                {skill.verified && (
                  <CircleCheck
                    size={14}
                    style={{ color: "var(--fn-text-brand)", flexShrink: 0 }}
                  />
                )}
                {requiresApiKey(skill) && (
                  <Tag
                    color="orange"
                    style={{
                      fontSize: 11,
                      lineHeight: "18px",
                      padding: "0 6px",
                      margin: 0,
                      flexShrink: 0,
                    }}
                  >
                    {t("skills.requiresApiKey")}
                  </Tag>
                )}
              </div>
              <div className={styles.hubCardDesc}>
                {skillDesc(skill) || t("skills.noDescription")}
              </div>
              <div className={styles.hubCardFooter}>
                {typeof skill.downloads === "number" && (
                  <span className={styles.hubCardStat}>
                    <Download size={14} /> {skill.downloads.toLocaleString()}
                  </span>
                )}
                <Button
                  size="small"
                  type={isInstalled(skill.slug) ? "default" : "primary"}
                  icon={
                    isInstalled(skill.slug) ? (
                      <RefreshCw size={14} />
                    ) : (
                      <Download size={14} />
                    )
                  }
                  loading={installingSlug === skill.slug}
                  onClick={(e) => {
                    e.stopPropagation();
                    void handleInstall(skill);
                  }}
                >
                  {onPick
                    ? isInstalled(skill.slug)
                      ? t("experts.skillAlreadySelected")
                      : t("experts.pickSkill")
                    : isInstalled(skill.slug)
                    ? t("skills.reinstall")
                    : t("skills.install")}
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      <SkillHubDetailDrawer
        open={drawerOpen}
        skill={selectedSkill}
        onClose={() => setDrawerOpen(false)}
        onInstall={(skill) => void handleInstall(skill)}
        installing={installingSlug === selectedSkill?.slug}
        isInstalled={!!selectedSkill && isInstalled(selectedSkill.slug)}
      />
    </div>
  );
}
