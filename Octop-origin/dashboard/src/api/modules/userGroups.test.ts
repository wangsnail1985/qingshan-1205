import { describe, expect, it, vi } from "vitest";

vi.mock("../request", () => ({ request: vi.fn(), requestUpload: vi.fn() }));

import { manualUserGroups, type UserGroup } from "./userGroups";

function group(
  id: string,
  syncRoleId: string | null = null,
): UserGroup {
  return {
    user_group_id: id,
    name: id,
    description: null,
    enabled: true,
    member_count: 0,
    sync_role_id: syncRoleId,
    created_at: 0,
    updated_at: 0,
  };
}

describe("manualUserGroups", () => {
  it("hides role-synced department groups from the admin user-groups list", () => {
    const rows = [
      group("G1", "jwc"),
      group("G2"),
      group("G3", "admin"),
    ];

    expect(manualUserGroups(rows).map((row) => row.user_group_id)).toEqual([
      "G2",
    ]);
  });

  it("keeps every group when none are role-synced", () => {
    const rows = [group("G1"), group("G2")];
    expect(manualUserGroups(rows)).toHaveLength(2);
  });
});
