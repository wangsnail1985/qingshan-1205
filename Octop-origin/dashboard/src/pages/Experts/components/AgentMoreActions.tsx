import { Dropdown, Tooltip } from "antd";
import type { MenuProps } from "antd";
import {
  Bot,
  Brain,
  MoreHorizontal,
  Notebook,
  Puzzle,
  Sparkles,
  Waypoints,
  Wrench,
} from "lucide-react";
import { useTranslation } from "react-i18next";

interface AgentMoreActionsProps {
  buttonClassName: string;
  onSkills: () => void;
  onSubagents: () => void;
  onTools: () => void;
  onPlugins: () => void;
  onMbti: () => void;
  onMemory: () => void;
  onChannels: () => void;
  /** Managed experts omit MBTI. Tools and plugins stay. */
  managed?: boolean;
}

/**
 * 「技能」入口下架开关（2026-12-14 用户要求隐藏专家卡片菜单里的技能项）。
 * 仅藏菜单项：onSkills/SkillCatalogDrawer 及技能抽屉本体保留，恢复改回 true。
 */
const SKILLS_MENU_ENABLED = false;

/** Overflow menu for expert catalog actions (skills / subagents / …). */
export default function AgentMoreActions({
  buttonClassName,
  onSkills,
  onSubagents,
  onTools,
  onPlugins,
  onMbti,
  onMemory,
  onChannels,
  managed = false,
}: AgentMoreActionsProps) {
  const { t } = useTranslation();

  const items: MenuProps["items"] = [
    ...(SKILLS_MENU_ENABLED
      ? [
          {
            key: "skills",
            icon: <Sparkles size={14} />,
            label: t("experts.skillsBtn"),
            onClick: onSkills,
          },
        ]
      : []),
    {
      key: "subagents",
      icon: <Bot size={14} />,
      label: t("experts.subagentsBtn"),
      onClick: onSubagents,
    },
    {
      key: "tools",
      icon: <Wrench size={14} />,
      label: t("experts.toolsBtn"),
      onClick: onTools,
    },
    {
      key: "plugins",
      icon: <Puzzle size={14} />,
      label: t("experts.pluginsBtn"),
      onClick: onPlugins,
    },
    ...(managed
      ? []
      : [
          {
            key: "mbti",
            icon: <Brain size={14} />,
            label: t("experts.mbtiBtn"),
            onClick: onMbti,
          },
        ]),
    {
      key: "memory",
      icon: <Notebook size={14} />,
      label: t("experts.memoryBtn"),
      onClick: onMemory,
    },
    {
      key: "channels",
      icon: <Waypoints size={14} />,
      label: t("experts.channelsBtn"),
      onClick: onChannels,
    },
  ];

  return (
    <Dropdown menu={{ items }} trigger={["click"]} placement="bottomRight">
      <Tooltip title={t("common.more")} mouseEnterDelay={0.5}>
        <button
          type="button"
          className={buttonClassName}
          aria-label={t("common.more")}
        >
          <MoreHorizontal size={13} />
        </button>
      </Tooltip>
    </Dropdown>
  );
}
