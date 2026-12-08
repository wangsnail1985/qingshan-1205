import { useCallback, useMemo, useRef, useState } from "react";
import { App } from "antd";

import { useTranslation } from "react-i18next";
import { requestBlob } from "../../../api/request";
import { useAsyncResource } from "../../../hooks/useAsyncResource";
import { showApiError } from "../../../utils/showApiToast";
import { publishedSkillsApi } from "../../../api/modules/publishedSkills";
import {
  userSkillsApi,
  type UserSkillFilePart,
  type UserSkillSummary,
} from "../../../api/modules/userSkills";
import { saveBlobAsFile } from "../../../utils/saveBlobAsFile";
import type { SkillDetail, SkillSpec } from "./useSkills";

/**
 * User-level skills library for the「我的技能」tab.
 *
 * The library is a *user asset* stored at ``users/<uid>/skills`` — skills
 * created / imported / installed from the market live there, independent of
 * any expert. Every expert mounts its owner's library at runtime, so no
 * per-workspace copies are involved anywhere anymore. The library view does
 * not change when the picked expert changes.
 */

/** Same list row shape as useSkills, so the tab components stay unchanged. */
export type { SkillDetail, SkillSpec };

interface ServerSummary {
  slug?: string;
  name: string;
  description: string;
  enabled: boolean;
  kind?: "workspace" | "builtin" | "package";
  emoji?: string;
  icon_url?: string;
  published_skill_id?: string | null;
  label?:
    | string
    | { zh?: string; en?: string; [key: string]: string | undefined };
  display_name?: string;
  corrupt?: boolean;
  source?: "user" | "market" | "published";
}

const toSpec = (row: ServerSummary): SkillSpec => ({
  slug: row.slug ?? row.name,
  name: row.name,
  description: row.description || "",
  enabled: row.enabled,
  kind:
    row.kind === "builtin"
      ? "builtin"
      : row.kind === "package"
      ? "package"
      : "workspace",
  emoji: row.emoji,
  iconUrl: row.icon_url,
  published_skill_id: row.published_skill_id ?? null,
  label: row.label,
  displayName: row.display_name,
  source: row.source,
});

const SKILL_EXISTS_CODES = new Set(["SKILL_ALREADY_EXISTS"]);

export function useUserSkills(
  _activeAgentId: string | null,
  options?: { enabled?: boolean },
) {
  const { t } = useTranslation();
  const { modal, message } = App.useApp();
  const enabled = options?.enabled !== false;

  const toFileParts = (
    files: Array<{ path: string; contentBase64: string }>,
  ): UserSkillFilePart[] =>
    files.map((file) => ({
      path: file.path,
      content_base64: file.contentBase64,
    }));

  /** Plaza rows keyed by source slug — tells us which slugs have a plaza
      entry (anyone's) and which belong to this user. */
  const plazaRef = useRef<Map<string, { id: string; mine: boolean }>>(
    new Map(),
  );

  const fetchAll = useCallback(async (): Promise<SkillSpec[]> => {
    const [rows, plaza] = await Promise.all([
      userSkillsApi.list(),
      publishedSkillsApi.list().catch(() => []),
    ]);
    const plazaMap = new Map<string, { id: string; mine: boolean }>();
    for (const row of plaza) {
      plazaMap.set(row.source_skill_slug, {
        id: row.id,
        mine: row.created_by_me === true,
      });
    }
    plazaRef.current = plazaMap;
    return rows.map((raw: UserSkillSummary) => {
      const spec = toSpec(raw as ServerSummary);
      // Market / plaza-installed copies are consumed content: no publish.
      spec.source = raw.source ?? "user";
      const entry = plazaMap.get(spec.slug);
      if (entry?.mine) spec.published_skill_id = entry.id;
      spec.publishedByMe = entry?.mine === true;
      spec.hasPlazaEntry = entry != null;
      return spec;
    });
  }, []);

  const {
    data: skills,
    loading,
    refresh: fetchSkills,
    setData: setSkills,
  } = useAsyncResource<SkillSpec[]>([], fetchAll, [fetchAll], {
    enabled,
    errorFallback: t("skills.loadFailed"),
    t,
    logLabel: "UserSkills",
  });

  const refreshAfter = useCallback(async () => {
    await fetchSkills();
  }, [fetchSkills]);

  const getDetail = useCallback(
    async (slug: string): Promise<SkillDetail | null> => {
      try {
        const row = await userSkillsApi.detail(slug);
        return {
          ...toSpec(row as ServerSummary),
          frontmatter: row.frontmatter || {},
          body: row.body || "",
          raw: row.raw || "",
        };
      } catch (error) {
        console.error("Failed to load skill detail", error);
        showApiError(error, t("skills.loadDetailFailed"), t);
        return null;
      }
    },
    [t],
  );

  const createSkill = useCallback(
    async (name: string, content: string): Promise<boolean> => {
      try {
        await userSkillsApi.create({ name, content });
        message.success(t("skills.createSuccess"));
        await refreshAfter();
        return true;
      } catch (error) {
        console.error("Failed to save skill", error);
        showApiError(error, t("skills.createFailed"), t);
        return false;
      }
    },
    [refreshAfter, t],
  );

  const updateSkill = useCallback(
    async (slug: string, content: string): Promise<boolean> => {
      try {
        await userSkillsApi.update(slug, { content });
        message.success(t("skills.updateSuccess"));
        await refreshAfter();
        return true;
      } catch (error) {
        console.error("Failed to update skill", error);
        showApiError(error, t("skills.updateFailed"), t);
        return false;
      }
    },
    [refreshAfter, t],
  );

  const toggleEnabled = useCallback(
    async (skill: SkillSpec): Promise<boolean> => {
      try {
        if (skill.enabled) {
          await userSkillsApi.disable(skill.slug);
        } else {
          await userSkillsApi.enable(skill.slug);
        }
        setSkills((prev) =>
          prev.map((s) =>
            s.slug === skill.slug ? { ...s, enabled: !skill.enabled } : s,
          ),
        );
        message.success(
          skill.enabled
            ? t("skills.disabledSuccess")
            : t("skills.enabledSuccess"),
        );
        return true;
      } catch (error) {
        console.error("Failed to toggle skill", error);
        showApiError(error, t("skills.operationFailed"), t);
        return false;
      }
    },
    [setSkills, t],
  );

  const deleteSkill = useCallback(
    async (skill: SkillSpec): Promise<boolean> => {
      const confirmed = await new Promise<boolean>((resolve) => {
        modal.confirm({
          title: t("common.delete"),
          content: t("skills.deleteConfirmContent", { slug: skill.slug }),
          okText: t("common.delete"),
          okType: "danger",
          cancelText: t("common.cancel"),
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        });
      });
      if (!confirmed) return false;
      await userSkillsApi.delete(skill.slug);
      message.success(t("skills.deleteSuccess"));
      await refreshAfter();
      return true;
    },
    [refreshAfter, t],
  );

  const exportSkills = useCallback(
    async (slugs: string[]): Promise<boolean> => {
      if (slugs.length === 0) return false;
      try {
        const blob = await requestBlob(`/users/me/skills/export`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ slugs }),
        });
        await saveBlobAsFile(
          blob,
          slugs.length === 1 ? `${slugs[0]}.zip` : "skills.zip",
        );
        return true;
      } catch (error) {
        console.error("Failed to export skills", error);
        showApiError(error, t("skills.exportSkillFailed"), t);
        return false;
      }
    },
    [t],
  );

  const [importing, setImporting] = useState(false);

  const importFromUrl = useCallback(
    async (
      bundleUrl: string,
      options?: { overwrite?: boolean },
    ): Promise<boolean> => {
      const trimmed = bundleUrl.trim();
      if (!trimmed) return false;
      try {
        setImporting(true);
        await userSkillsApi.importFromUrl({
          bundle_url: trimmed,
          enable: true,
          overwrite: Boolean(options?.overwrite),
        });
        message.success(t("skills.importSuccess"));
        await refreshAfter();
        return true;
      } catch (error) {
        showApiError(error, t("skills.importFailed"), t);
        return false;
      } finally {
        setImporting(false);
      }
    },
    [refreshAfter, t],
  );

  const importFromZip = useCallback(
    async (
      skillsToImport: Array<{
        slug: string;
        files: Array<{ path: string; contentBase64: string }>;
      }>,
      options?: { overwrite?: boolean },
    ) => {
      const overwrite = Boolean(options?.overwrite);
      let imported = 0;
      let skipped = 0;
      let failed = 0;
      setImporting(true);
      try {
        for (const skill of skillsToImport) {
          try {
            await userSkillsApi.create({
              name: skill.slug,
              files: toFileParts(skill.files),
              overwrite,
            });
            imported += 1;
          } catch (error) {
            if (
              !overwrite &&
              SKILL_EXISTS_CODES.has(
                // eslint-disable-next-line @typescript-eslint/no-explicit-any
                (error as any)?.payload?.error?.code ?? "",
              )
            ) {
              skipped += 1;
            } else {
              failed += 1;
            }
          }
        }
        await refreshAfter();
        message.success(
          t("skills.zipImportSummary", { imported, skipped, failed }),
        );
        return { imported, skipped, failed };
      } finally {
        setImporting(false);
      }
    },
    [refreshAfter, t],
  );

  const handlePublish = useCallback(
    async (slug: string): Promise<boolean> => {
      try {
        await userSkillsApi.publish(slug);
        message.success(t("skills.publishSuccess"));
        await refreshAfter();
        return true;
      } catch (error) {
        console.error("Failed to publish skill", error);
        showApiError(error, t("skills.publishFailed"), t);
        return false;
      }
    },
    [refreshAfter, t],
  );

  return useMemo(
    () => ({
      skills,
      loading,
      fetchSkills,
      getDetail,
      createSkill,
      updateSkill,
      importFromUrl,
      importFromZip,
      exportSkills,
      importing,
      toggleEnabled,
      deleteSkill,
      handlePublish,
    }),
    [
      skills,
      loading,
      fetchSkills,
      getDetail,
      createSkill,
      updateSkill,
      importFromUrl,
      importFromZip,
      exportSkills,
      importing,
      toggleEnabled,
      deleteSkill,
      handlePublish,
    ],
  );
}
