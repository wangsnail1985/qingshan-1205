import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type CSSProperties,
} from "react";
import { Empty, Spin, Switch, Tooltip } from "antd";
import { useTranslation } from "react-i18next";
import cx from "classnames";
import { message } from "@/utils/antdMessage";
import {
  agentToolsApi,
  type ToolSettingsItem,
} from "../../../api/modules/agentTools";
import { builtinToolIcon } from "../../../utils/builtinToolIcons";
import styles from "./ToolsPanel.module.less";

const CATEGORY_ORDER = [
  "filesystem",
  "orchestration",
  "interaction",
  "web",
  "media",
  "memory",
  "cron",
  "office",
  "knowledge",
  "mobile",
  "teams",
  "misc",
] as const;

/** Icon square fill per category. */
const CATEGORY_ACCENT: Record<string, string> = {
  filesystem: "#3B82F6",
  orchestration: "#8B5CF6",
  interaction: "#14B8A6",
  web: "#22C55E",
  media: "#EC4899",
  memory: "#F59E0B",
  cron: "#6366F1",
  office: "#2563EB",
  knowledge: "#10B981",
  mobile: "#0EA5E9",
  teams: "#F97316",
  misc: "#64748B",
};

function toolKey(tool: ToolSettingsItem): string {
  return tool.source === "plugin"
    ? `plugin:${tool.plugin_id ?? ""}:${tool.name}`
    : `builtin:${tool.name}`;
}

interface ToolsPanelProps {
  agentId: string | null;
  /** Managed experts only list tools Octop can attach. */
  managed?: boolean;
}

/**
 * Built-in tools enable/disable surface shared by Personalization and Experts.
 *
 * §12.43: plugin-provided tools no longer render here — they are second-level
 * switches inside each plugin's detail drawer on the 插件 page.
 */
export default function ToolsPanel({
  agentId,
  managed = false,
}: ToolsPanelProps) {
  const { t } = useTranslation();
  const [loading, setLoading] = useState(false);
  const [savingKey, setSavingKey] = useState<string | null>(null);
  const [tools, setTools] = useState<ToolSettingsItem[]>([]);
  const [enabledMap, setEnabledMap] = useState<Record<string, boolean>>({});

  const applyTools = useCallback((all: ToolSettingsItem[]) => {
    const filtered = all.filter((tool) => tool.source === "builtin");
    setTools(filtered);
    const next: Record<string, boolean> = {};
    for (const tool of filtered) {
      next[toolKey(tool)] = tool.enabled;
    }
    setEnabledMap(next);
  }, []);

  const load = useCallback(async () => {
    if (!agentId) {
      setTools([]);
      setEnabledMap({});
      return;
    }
    setLoading(true);
    try {
      const res = await agentToolsApi.get(agentId);
      applyTools(res.tools);
    } catch (err) {
      message.error(
        err instanceof Error ? err.message : t("toolSettings.loadFailed"),
      );
      setTools([]);
      setEnabledMap({});
    } finally {
      setLoading(false);
    }
  }, [agentId, applyTools, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const builtinGroups = useMemo(() => {
    const byCategory = new Map<string, ToolSettingsItem[]>();
    for (const tool of tools) {
      const list = byCategory.get(tool.category) ?? [];
      list.push(tool);
      byCategory.set(tool.category, list);
    }
    const ordered = CATEGORY_ORDER.filter((c) => byCategory.has(c));
    const extras = [...byCategory.keys()]
      .filter(
        (c) => !CATEGORY_ORDER.includes(c as (typeof CATEGORY_ORDER)[number]),
      )
      .sort();
    return [...ordered, ...extras].map((category) => ({
      key: category,
      title: t(`toolSettings.categories.${category}`, {
        defaultValue: category,
      }),
      tools: byCategory.get(category) ?? [],
    }));
  }, [tools, t]);

  const handleToggle = async (tool: ToolSettingsItem, enabled: boolean) => {
    if (!agentId || !tool.disableable) return;
    // Globally disabled plugins stay unavailable — don't persist a false "on".
    if (tool.available === false && enabled) return;
    const key = toolKey(tool);
    const prev = enabledMap[key] ?? tool.enabled;
    setEnabledMap((cur) => ({ ...cur, [key]: enabled }));
    setSavingKey(key);
    try {
      const res = await agentToolsApi.patch(agentId, tool.name, {
        enabled,
        source: tool.source,
        plugin_id: tool.plugin_id ?? undefined,
      });
      applyTools(res.tools);
    } catch (err) {
      setEnabledMap((cur) => ({ ...cur, [key]: prev }));
      message.error(
        err instanceof Error ? err.message : t("toolSettings.saveFailed"),
      );
    } finally {
      setSavingKey(null);
    }
  };

  const renderSwitch = (tool: ToolSettingsItem) => {
    const key = toolKey(tool);
    const checked = enabledMap[key] ?? tool.enabled;
    const switchEl = (
      <Switch
        size="small"
        checked={checked && tool.available !== false}
        disabled={
          !tool.disableable || tool.available === false || savingKey === key
        }
        loading={savingKey === key}
        onChange={(value) => void handleToggle(tool, value)}
        onClick={(_, e) => e.stopPropagation()}
      />
    );
    if (!tool.disableable) {
      return (
        <Tooltip title={t("toolSettings.criticalHint")}>
          <span>{switchEl}</span>
        </Tooltip>
      );
    }
    return switchEl;
  };

  if (!agentId) {
    return (
      <Empty
        description={t("skills.noAgentSelected")}
        style={{ marginTop: 64 }}
      />
    );
  }

  if (loading) {
    return (
      <div className={styles.loading}>
        <Spin />
      </div>
    );
  }

  if (tools.length === 0) {
    return <Empty description={t("toolSettings.empty")} />;
  }

  return (
    <div className={styles.panel}>
      <p className={styles.hint}>
        {t(managed ? "toolSettings.hintManaged" : "toolSettings.hint")}
      </p>
      <div className={styles.groups}>
        {builtinGroups.map((group) => (
          <section key={group.key} className={styles.group}>
            <h3 className={styles.groupTitle}>{group.title}</h3>
            <div className={styles.grid}>
              {group.tools.map((tool) => {
                const key = toolKey(tool);
                const accent =
                  CATEGORY_ACCENT[tool.category] ?? CATEGORY_ACCENT.misc;
                const Icon = builtinToolIcon(tool.name);
                return (
                  <div
                    key={key}
                    className={cx(
                      styles.card,
                      tool.available === false && styles.cardUnavailable,
                    )}
                    style={
                      {
                        "--tool-accent": accent,
                      } as CSSProperties
                    }
                  >
                    <div className={styles.icon} aria-hidden>
                      <Icon size={18} strokeWidth={2.2} />
                    </div>
                    <div className={styles.cardBody}>
                      <div className={styles.labelRow}>
                        <div className={styles.label} title={tool.label}>
                          {tool.label}
                        </div>
                        {tool.available === false ? (
                          <Tooltip title={t("toolSettings.unavailableHint")}>
                            <span className={styles.unavailableBadge}>
                              {t("toolSettings.unavailable")}
                            </span>
                          </Tooltip>
                        ) : null}
                      </div>
                      <div className={styles.name} title={tool.name}>
                        {tool.name}
                      </div>
                    </div>
                    <div className={styles.cardAction}>
                      {renderSwitch(tool)}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
