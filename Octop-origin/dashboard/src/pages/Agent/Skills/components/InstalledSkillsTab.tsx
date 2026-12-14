import { useMemo, useState, useCallback, useEffect } from "react";
import { Checkbox, Form, Modal, Segmented, Tooltip } from "antd";
import { message } from "@/utils/antdMessage";
import {
  Download,
  FileDown,
  LayoutGrid,
  List,
  Plus,
  RefreshCw,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import AgentSelector from "../../../../components/AgentSelector";
import { useAgent } from "../../../../context/AgentContext";
import { isAgentChatReady } from "../../../../utils/agentError";
import { CardSkeleton } from "../../../../components/Skeleton";
import { useCardTableView } from "../../../../hooks/useCardTableView";
import { OctopEmptyMascot } from "../../../../components/EmptyState";
import StreamSetupGuide from "../../../../components/StreamSetupGuide/StreamSetupGuide";
import { SkillCard } from "./SkillCard";
import { publishedSkillsApi } from "../../../../api/modules/publishedSkills";
import { apiErrorMessage } from "../../../../utils/apiError";
import { SkillDrawer, type SkillFormValues } from "./SkillDrawer";
import { SkillImportModal } from "./SkillImportModal";
import SkillsTable from "./SkillsTable";
import type { SkillDetail, SkillSpec } from "../useSkills";
import styles from "../index.module.less";

interface InstalledSkillsTabProps {
  kind: "custom" | "builtin";
  agentId: string;
  skills: SkillSpec[];
  loading: boolean;
  fetchSkills: () => Promise<void>;
  getDetail: (slug: string) => Promise<SkillDetail | null>;
  createSkill: (name: string, content: string) => Promise<boolean>;
  updateSkill: (slug: string, content: string) => Promise<boolean>;
  importFromUrl: (
    bundleUrl: string,
    options?: { overwrite?: boolean },
  ) => Promise<boolean>;
  importFromZip: (
    skills: Array<{
      slug: string;
      files: Array<{ path: string; contentBase64: string }>;
    }>,
    options?: { overwrite?: boolean },
  ) => Promise<
    | false
    | {
        imported: number;
        skipped: number;
        failed: number;
      }
  >;
  importing: boolean;
  toggleEnabled: (skill: SkillSpec) => Promise<boolean>;
  deleteSkill: (skill: SkillSpec) => Promise<boolean>;
  exportSkills: (slugs: string[]) => Promise<boolean>;
  /** Publish a library skill to the plaza (user-library source). */
  handlePublish: (slug: string) => Promise<boolean>;
  /**
   * 「我的技能」页签：当前专家实际挂载的库技能 slug（专家技能列表里
   * kind=workspace 的行）。提供的卡片仅当技能在此集合内才显示「已启用」
   * 徽标——用户库是账号级资产，未挂到该专家的技能不算「已启用」。
   * 不传或为 null（列表未就绪/内置页签）时徽标保持原行为。
   */
  mountedSkillSlugs?: Set<string> | null;
  /**
   * 内置技能页签的专家下拉：提供时由调用方决定作用域（个人化页面按本页作用域，
   * 不跟随对话里选中的团队）；不提供则沿用全局当前专家。
   */
  onExpertChange?: (agentId: string) => void;
}

export default function InstalledSkillsTab({
  kind,
  agentId,
  skills,
  loading,
  fetchSkills,
  getDetail,
  createSkill,
  updateSkill,
  importFromUrl,
  importFromZip,
  importing,
  toggleEnabled,
  deleteSkill,
  exportSkills,
  handlePublish,
  mountedSkillSlugs,
  onExpertChange,
}: InstalledSkillsTabProps) {
  const { t } = useTranslation();
  const { agents } = useAgent();
  const workspaceReady = useMemo(
    () =>
      isAgentChatReady(
        agents.find((agent) => agent.agent_id === agentId)?.state,
      ),
    [agentId, agents],
  );

  const { viewMode, setViewMode, showCardView } = useCardTableView("card");
  const [refreshing, setRefreshing] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [editingSkill, setEditingSkill] = useState<SkillDetail | null>(null);
  const [hoverKey, setHoverKey] = useState<string | null>(null);
  const [form] = Form.useForm<SkillFormValues>();
  const [selectedSlugs, setSelectedSlugs] = useState<Set<string>>(
    () => new Set(),
  );

  const filteredSkills = useMemo(
    () =>
      skills
        .filter((s) =>
          kind === "builtin" ? s.kind === "builtin" : s.kind === "workspace",
        )
        .slice()
        .sort((a, b) => {
          if (a.enabled && !b.enabled) return -1;
          if (!a.enabled && b.enabled) return 1;
          return a.slug.localeCompare(b.slug);
        }),
    [skills, kind],
  );

  useEffect(() => {
    const live = new Set(filteredSkills.map((skill) => skill.slug));
    setSelectedSlugs((current) => {
      const next = new Set([...current].filter((slug) => live.has(slug)));
      return next.size === current.size ? current : next;
    });
  }, [filteredSkills]);

  const selectedSkills = useMemo(
    () => filteredSkills.filter((skill) => selectedSlugs.has(skill.slug)),
    [filteredSkills, selectedSlugs],
  );
  const allSelected =
    filteredSkills.length > 0 &&
    selectedSkills.length === filteredSkills.length;

  const toggleSelected = (slug: string) => {
    setSelectedSlugs((current) => {
      const next = new Set(current);
      if (next.has(slug)) next.delete(slug);
      else next.add(slug);
      return next;
    });
  };

  const toggleSelectAll = () => {
    setSelectedSlugs(
      allSelected
        ? new Set()
        : new Set(filteredSkills.map((skill) => skill.slug)),
    );
  };

  const onViewChange = (value: string | number) => {
    setViewMode(value === "table" ? "table" : "card");
  };

  const handleRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await fetchSkills();
    } finally {
      setRefreshing(false);
    }
  }, [fetchSkills]);

  const handleCreate = () => {
    setEditingSkill(null);
    form.resetFields();
    setDrawerOpen(true);
  };

  // 专家栏的「创建/导入技能」按钮(Personalization 页)通过事件桥接触发本面板
  useEffect(() => {
    if (kind !== "custom") return;
    const handler = (event: Event) => {
      const action = (event as CustomEvent<string>).detail;
      if (action === "create") handleCreate();
      else if (action === "import") setImportModalOpen(true);
    };
    window.addEventListener("octop:skills-installed-action", handler);
    return () =>
      window.removeEventListener("octop:skills-installed-action", handler);
  }, [kind, handleCreate]);

  const handleEdit = async (skill: SkillSpec) => {
    const detail = await getDetail(skill.slug);
    if (detail) {
      setEditingSkill(detail);
      setDrawerOpen(true);
    }
  };

  const handleToggleEnabled = async (
    skill: SkillSpec,
    e?: React.MouseEvent,
  ) => {
    e?.stopPropagation();
    await toggleEnabled(skill);
  };

  const handleDelete = async (skill: SkillSpec, e?: React.MouseEvent) => {
    e?.stopPropagation();
    await deleteSkill(skill);
  };

  const handlePublishSkill = async (skill: SkillSpec) => {
    await handlePublish(skill.slug);
  };

  const handlePublishedManage = async (
    skill: SkillSpec,
    action: "refresh" | "unpublish",
  ) => {
    if (!skill.published_skill_id) return;
    if (action === "unpublish") {
      Modal.confirm({
        title: t("skills.unpublishConfirm"),
        onOk: async () => {
          try {
            await publishedSkillsApi.unpublish(
              skill.published_skill_id as string,
            );
            message.success(t("skills.unpublishSuccess"));
            await fetchSkills();
          } catch (err) {
            message.error(apiErrorMessage(err, t("skills.publishFailed"), t));
          }
        },
      });
      return;
    }
    try {
      await publishedSkillsApi.refresh(skill.published_skill_id);
      message.success(t("skills.refreshSuccess"));
      await fetchSkills();
    } catch (err) {
      message.error(apiErrorMessage(err, t("skills.publishFailed"), t));
    }
  };

  const handleDrawerClose = () => {
    setDrawerOpen(false);
    setEditingSkill(null);
  };

  const handleSubmit = async (values: SkillFormValues) => {
    const content = values.content ?? "";
    const ok = editingSkill
      ? await updateSkill(editingSkill.slug, content)
      : await createSkill(values.name, content);
    if (ok) setDrawerOpen(false);
  };

  const listContent =
    loading && skills.length === 0 ? (
      <CardSkeleton count={6} />
    ) : filteredSkills.length === 0 ? (
      kind === "builtin" ? (
        <StreamSetupGuide
          wide
          plain
          icon={<OctopEmptyMascot />}
          title={t("skills.builtinEmptyTitle")}
          description={t("skills.builtinEmptyDesc")}
          steps={[
            {
              label: t("skills.builtinEmptyStepReady"),
              detail: t("skills.builtinEmptyStepReadyDetail"),
            },
            {
              label: t("skills.builtinEmptyStepUse"),
              detail: t("skills.builtinEmptyStepUseDetail"),
            },
          ]}
        />
      ) : (
        <StreamSetupGuide
          wide
          plain
          icon={<OctopEmptyMascot />}
          title={t("skills.customEmptyTitle")}
          description={t("skills.customEmptyDesc")}
          steps={[
            {
              label: t("skills.customEmptyStepCreate"),
              detail: t("skills.customEmptyStepCreateDetail"),
            },
            {
              label: t("skills.customEmptyStepImport"),
              detail: t("skills.customEmptyStepImportDetail"),
            },
            {
              label: t("skills.customEmptyStepUse"),
              detail: t("skills.customEmptyStepUseDetail"),
            },
          ]}
          primaryAction={{
            label: t("skills.createSkill"),
            onClick: handleCreate,
            icon: <Plus size={14} />,
          }}
          secondaryAction={{
            label: t("skills.importSkills"),
            onClick: () => setImportModalOpen(true),
            icon: <Download size={14} />,
            type: "default",
          }}
        />
      )
    ) : showCardView ? (
      <div className={styles.skillsGrid}>
        {filteredSkills.map((skill) => (
          <SkillCard
            key={`${skill.kind}-${skill.slug}`}
            skill={skill}
            isHover={hoverKey === skill.slug}
            mounted={
              kind === "custom" && mountedSkillSlugs
                ? mountedSkillSlugs.has(skill.slug)
                : true
            }
            onClick={() => void handleEdit(skill)}
            onMouseEnter={() => setHoverKey(skill.slug)}
            onMouseLeave={() => setHoverKey(null)}
            onToggleEnabled={(e) => void handleToggleEnabled(skill, e)}
            onDelete={
              kind === "custom" ? (e) => void handleDelete(skill, e) : undefined
            }
            selected={kind === "custom" && selectedSlugs.has(skill.slug)}
            onToggleSelected={
              kind === "custom" ? () => toggleSelected(skill.slug) : undefined
            }
            publishedSkillId={skill.published_skill_id}
            canPublish={
              kind === "custom" &&
              skill.source === "user" &&
              (!skill.hasPlazaEntry || skill.publishedByMe === true)
            }
            canDelete={kind === "custom"}
            onPublish={
              kind === "custom"
                ? () => void handlePublishSkill(skill)
                : undefined
            }
            onPublishedManage={
              kind === "custom"
                ? (action) => void handlePublishedManage(skill, action)
                : undefined
            }
          />
        ))}
      </div>
    ) : (
      <SkillsTable
        skills={filteredSkills}
        kind={kind}
        onView={(skill) => void handleEdit(skill)}
        onToggleEnabled={(skill) => void handleToggleEnabled(skill)}
        onDelete={
          kind === "custom" ? (skill) => void handleDelete(skill) : undefined
        }
        canDeleteRow={kind === "custom" ? () => true : undefined}
        selectedSlugs={kind === "custom" ? selectedSlugs : undefined}
        onSelectedSlugsChange={
          kind === "custom"
            ? (slugs) => setSelectedSlugs(new Set(slugs))
            : undefined
        }
      />
    );

  return (
    <>
      <div className={styles.gridToolbar}>
        {kind === "builtin" ? (
          /* 内置技能按专家配置：左侧放专家下拉（写入全局当前专家），
             替代原「共 N 个技能」计数。AgentSelector 根节点默认
             width:100%，此处收窄保证与右侧视图切换同一行。 */
          <AgentSelector
            variant="dropdown"
            showLabel={false}
            style={{ width: "auto", maxWidth: "60%" }}
            {...(onExpertChange
              ? { value: agentId, onChange: onExpertChange }
              : {})}
          />
        ) : (
          <span className={styles.gridCount}>
            {kind === "custom" && showCardView && filteredSkills.length > 0 ? (
              <Checkbox
                checked={allSelected}
                indeterminate={selectedSkills.length > 0 && !allSelected}
                onChange={toggleSelectAll}
              >
                {t("skills.totalCount", { count: filteredSkills.length })}
              </Checkbox>
            ) : (
              t("skills.totalCount", { count: filteredSkills.length })
            )}
          </span>
        )}
        <div className={styles.gridToolbarRight}>
          <Segmented
            size="small"
            value={viewMode}
            onChange={onViewChange}
            options={[
              {
                value: "card",
                label: (
                  <span className={styles.viewModeLabel}>
                    <LayoutGrid size={14} />
                    {t("experts.viewCard")}
                  </span>
                ),
              },
              {
                value: "table",
                label: (
                  <span className={styles.viewModeLabel}>
                    <List size={14} />
                    {t("experts.viewTable")}
                  </span>
                ),
              },
            ]}
          />
          <Tooltip title={t("common.refresh")}>
            <button
              type="button"
              className={styles.toolbarIconBtn}
              onClick={() => void handleRefresh()}
              disabled={refreshing || loading}
            >
              <RefreshCw
                size={14}
                className={refreshing ? styles.spinning : undefined}
              />
            </button>
          </Tooltip>
          {kind === "custom" ? (
            <>
              <button
                type="button"
                className={styles.toolbarBtn}
                disabled={selectedSkills.length === 0}
                onClick={() =>
                  void exportSkills(selectedSkills.map((skill) => skill.slug))
                }
              >
                <FileDown size={14} />
                {t("skills.exportSelected", { count: selectedSkills.length })}
              </button>
"

            </>
          ) : null}
        </div>
      </div>

      {kind === "custom" ? (
        <SkillImportModal
          open={importModalOpen}
          importing={importing}
          onClose={() => setImportModalOpen(false)}
          onImportUrl={importFromUrl}
          onImportZip={importFromZip}
        />
      ) : null}

      <div className={styles.skillsListArea}>{listContent}</div>

      <SkillDrawer
        open={drawerOpen}
        editingSkill={editingSkill}
        form={form}
        agentId={agentId}
        workspaceReady={workspaceReady}
        /* 我的技能页签存用户库，文件树走 /users/me/skills/{slug}/tree；
           内置页签的技能文件在专家工作区 _builtin_skills，保持 workspace。 */
        fileSource={kind === "custom" ? "library" : "workspace"}
        onClose={handleDrawerClose}
        onSubmit={handleSubmit}
      />
    </>
  );
}
