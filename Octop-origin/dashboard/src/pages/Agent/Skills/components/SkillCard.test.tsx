import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { SkillCard } from "./SkillCard";
import type { SkillSpec } from "../useSkills";

/**
 * 「已启用」徽标语义：只有专家实际挂载的库技能才显示徽标。
 * 用户级启用开关（skill.enabled）仍驱动启用/禁用按钮与删除守卫。
 */

const baseSkill: SkillSpec = {
  slug: "briefing",
  name: "briefing",
  description: "compress long reports",
  enabled: true,
  kind: "workspace",
};

function renderCard(overrides: Partial<Parameters<typeof SkillCard>[0]> = {}) {
  return render(
    <SkillCard
      skill={baseSkill}
      isHover={false}
      onClick={() => {}}
      onMouseEnter={() => {}}
      onMouseLeave={() => {}}
      onToggleEnabled={() => {}}
      {...overrides}
    />,
  );
}

describe("SkillCard enabled badge", () => {
  it("shows the badge for an enabled skill mounted on the expert", () => {
    renderCard({ mounted: true });
    expect(screen.getByText(/common\.enabled/)).toBeInTheDocument();
  });

  it("hides the badge when the skill is not mounted on this expert", () => {
    renderCard({ mounted: false });
    expect(screen.queryByText(/common\.enabled/)).not.toBeInTheDocument();
    // The user-level toggle stays available: the switch is a library-level
    // action, independent of whether this expert carries the skill.
    expect(screen.getByRole("button", { name: "common.disable" })).toBeInTheDocument();
  });

  it("defaults to mounted so standalone usages keep the badge", () => {
    renderCard();
    expect(screen.getByText(/common\.enabled/)).toBeInTheDocument();
  });

  it("never shows the badge for a disabled skill", () => {
    renderCard({ mounted: true, skill: { ...baseSkill, enabled: false } });
    expect(screen.queryByText(/common\.enabled/)).not.toBeInTheDocument();
  });
});
