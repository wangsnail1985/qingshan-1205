import { describe, expect, it } from "vitest";
import type { OctopUser } from "../api/modules/auth";
import { buildNavSections } from "./sidebarNav";
import {
  createGroup,
  deleteGroup,
  editorFromCatalog,
  layoutFromEditor,
  placeItem,
  sectionsFromLayout,
  visibleEditorGroups,
} from "./sidebarNavLayout";

const adminUser = {
  id: 1,
  username: "admin",
  role: "admin",
  permissions: ["*"],
} as OctopUser;

const limitedUser = {
  id: 2,
  username: "ada",
  role: "user",
  permissions: [],
} as OctopUser;

function catalog() {
  return buildNavSections(adminUser, { mobileEnabled: true });
}

describe("sidebarNavLayout", () => {
  it("keeps the default catalog when no layout is saved", () => {
    const sections = catalog();
    expect(sectionsFromLayout(sections, null)).toBe(sections);
    const editor = editorFromCatalog(sections, null);
    expect(editor.ungrouped).toEqual([
      "chat",
      "experts",
      "tasks",
      "token-usage",
    ]);
    // 文档默认归入「设置」组首项。
    expect(editor.itemsByGroup.settings?.slice(0, 2)).toEqual([
      "office",
      "personalization",
    ]);
    expect(editor.groups.map((group) => group.id)).toEqual([
      "settings",
      "control",
      "admin",
    ]);
    expect(editor.hidden).toEqual([]);
  });

  it("omits empty groups and hidden items from the sidebar", () => {
    const sections = catalog();
    const applied = sectionsFromLayout(sections, {
      groups: [
        { id: "settings", name: "配置" },
        { id: "control" },
        { id: "c_emptygrp1", name: "空组" },
      ],
      items: [
        { key: "chat" },
        { key: "personalization", group: "settings" },
        { key: "token-usage", hidden: true },
        { key: "workbench", group: "control" },
      ],
    });
    expect(applied.map((section) => section.id ?? "front")).toEqual([
      "front",
      "settings",
      "control",
    ]);
    // experts/tasks 缺失于已保存布局，恢复到前栏默认位置。
    expect(applied[0]?.items.map((item) => item.key)).toEqual([
      "chat",
      "experts",
      "tasks",
    ]);
    expect(applied[1]?.title).toBe("配置");
    // office 缺失于已保存布局，恢复到「设置」组默认位置（首项）；
    // 其余缺失项（channels/connectors/knowledge-bases）按目录顺序补齐其后。
    expect(applied[1]?.items.map((item) => item.key)).toEqual([
      "office",
      "personalization",
      "channels",
      "connectors",
      "knowledge-bases",
    ]);
    expect(applied[2]?.groupKey).toBe("nav.control");
  });

  it("restores keys missing from a saved layout to their default spots", () => {
    const editor = editorFromCatalog(catalog(), {
      groups: [{ id: "settings" }],
      items: [
        { key: "chat" },
        { key: "token-usage", hidden: true },
      ],
    });
    expect(editor.ungrouped).toEqual(["chat", "experts", "tasks"]);
    expect(editor.itemsByGroup.settings?.slice(0, 2)).toEqual([
      "office",
      "personalization",
    ]);
    expect(editor.hidden).toEqual(["token-usage"]);
    const shown = sectionsFromLayout(catalog(), {
      groups: [{ id: "settings" }],
      items: [
        { key: "chat" },
        { key: "token-usage", hidden: true },
      ],
    })
      .flatMap((section) => section.items.map((item) => item.key));
    expect(shown).toContain("experts");
    expect(shown).toContain("office");
    expect(shown).not.toContain("token-usage");
  });

  it("moves a deleted group's items to the front of the ungrouped list", () => {
    const editor = editorFromCatalog(catalog(), null);
    const next = deleteGroup(editor, "settings");
    expect(next.groups.map((group) => group.id)).toEqual(["control", "admin"]);
    expect(next.ungrouped.slice(0, 2)).toEqual(["office", "personalization"]);
    expect(next.ungrouped).toContain("chat");
  });

  it("places an item before another and can hide it", () => {
    const editor = editorFromCatalog(catalog(), null);
    const moved = placeItem(editor, "tasks", { kind: "ungrouped" }, "chat");
    expect(moved.ungrouped.slice(0, 2)).toEqual(["tasks", "chat"]);
    const hidden = placeItem(moved, "tasks", { kind: "hidden" }, null);
    expect(hidden.ungrouped).not.toContain("tasks");
    expect(hidden.hidden).toContain("tasks");
    const layout = layoutFromEditor(hidden);
    expect(layout.items.find((item) => item.key === "tasks")?.hidden).toBe(
      true,
    );
  });

  it("omits nav items and built-in groups the user cannot access", () => {
    const sections = buildNavSections(limitedUser, { mobileEnabled: false });
    const editor = editorFromCatalog(sections, {
      groups: [
        { id: "settings" },
        { id: "admin" },
        { id: "c_aabbccdd", name: "常用" },
      ],
      items: [
        { key: "chat" },
        { key: "admin-users", group: "admin" },
        { key: "channels", group: "settings" },
        { key: "personalization", group: "settings" },
      ],
    });
    const shown = [
      ...editor.ungrouped,
      ...Object.values(editor.itemsByGroup).flat(),
      ...editor.hidden,
    ];
    expect(shown).not.toContain("admin-users");
    expect(shown).not.toContain("channels");
    expect(shown).toContain("chat");
    expect(shown).toContain("office");
    expect(shown).not.toContain("personalization");
    // office 恢复进「设置」组后，该组因有可见项而重新显示。
    expect(
      visibleEditorGroups(editor, sections).map((group) => group.id),
    ).toEqual(["settings", "c_aabbccdd"]);
  });

  it("keeps a new empty group only in the editor", () => {
    const editor = createGroup(
      editorFromCatalog(catalog(), null),
      "c_aabbccdd",
      "常用",
    );
    expect(editor.groups.at(-1)?.name).toBe("常用");
    const applied = sectionsFromLayout(catalog(), layoutFromEditor(editor));
    expect(applied.some((section) => section.id === "c_aabbccdd")).toBe(false);
  });
});
