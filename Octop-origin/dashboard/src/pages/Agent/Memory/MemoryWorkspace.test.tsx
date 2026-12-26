import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import MemoryPanel from "./MemoryPanel";

vi.mock("../../../hooks/useCurrentUser", () => ({
  useCurrentUser: () => ({ role: "admin", permissions: ["memory"] }),
}));

vi.mock("./MemoryWorkspace", () => ({
  default: ({ area }: { area: string }) => <div>工作区 {area}</div>,
}));

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <MemoryPanel />
    </MemoryRouter>,
  );
}

describe("账号记忆页的路由分发", () => {
  it("默认落在概览", () => {
    renderAt("/personalization/memory");
    expect(screen.getByText("工作区 overview")).toBeTruthy();
  });

  it("记忆树路由打开图谱区", () => {
    renderAt("/personalization/memory/library");
    expect(screen.getByText("工作区 library")).toBeTruthy();
  });

  it("对话记录路由", () => {
    renderAt("/personalization/memory/conversations");
    expect(screen.getByText("工作区 conversations")).toBeTruthy();
  });

  it("设置路由", () => {
    renderAt("/personalization/memory/settings");
    expect(screen.getByText("工作区 settings")).toBeTruthy();
  });

  it("旧的关心设置链接落到新的关心区域", () => {
    renderAt("/personalization/memory/care");
    expect(screen.getByText("工作区 care")).toBeTruthy();
  });

  it("旧的情绪日记链接落到新的日记区域", () => {
    renderAt("/personalization/memory/episodes");
    expect(screen.getByText("工作区 episodes")).toBeTruthy();
  });
});
