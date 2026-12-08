import { describe, expect, it } from "vitest";
import {
  blocksAcpOutbound,
  blocksAcpOutboundFromConfig,
  isHostRootDir,
  normalizeRootDir,
} from "./agentBackendForm";

describe("skill package backend gates", () => {
  it("normalizes host root sentinels", () => {
    expect(normalizeRootDir(undefined)).toBe("/");
    expect(normalizeRootDir("")).toBe("/");
    expect(normalizeRootDir("/")).toBe("/");
    expect(normalizeRootDir("/tmp/project/")).toBe("/tmp/project");
    expect(isHostRootDir("/")).toBe(true);
    expect(isHostRootDir("/tmp/project")).toBe(false);
    expect(isHostRootDir("C:/")).toBe(true);
    expect(isHostRootDir("C:\\")).toBe(true);
    expect(isHostRootDir("D:")).toBe(true);
    expect(isHostRootDir("C:/Users")).toBe(false);
  });





  it("locks ACP runner UI under directory sandbox", () => {
    expect(
      blocksAcpOutboundFromConfig({
        backend: { type: "local_shell", root_dir: "/", virtual_mode: true },
      }),
    ).toBe(false);
    expect(
      blocksAcpOutboundFromConfig({
        backend: { type: "local_shell", root_dir: "", virtual_mode: true },
      }),
    ).toBe(false);
    expect(
      blocksAcpOutbound({
        backendChoice: "local_shell",
        rootDir: "/tmp/agents/main",
        workspaceDir: "/tmp/agents/main",
      }),
    ).toBe(false);
    expect(
      blocksAcpOutboundFromConfig({
        backend: {
          type: "local_shell",
          root_dir: "/tmp/project",
          virtual_mode: true,
        },
      }),
    ).toBe(true);
    expect(
      blocksAcpOutboundFromConfig({
        backend: { type: "named", name: "my_docker_sandbox" },
      }),
    ).toBe(true);
  });
});
