/**
 * Tools surface for Personalization and the expert tool drawer.
 *
 * §12.43: the「插件工具」tab is retired — plugin-provided tools are managed
 * as second-level switches inside each plugin's detail drawer on the 插件
 * page, so this surface renders the built-in tools only.
 */

import ToolsPanel from "./ToolsPanel";

interface ToolsTabsProps {
  agentId: string | null;
  /** Managed experts only list tools Octop can attach. */
  managed?: boolean;
}

export default function ToolsTabs({ agentId, managed = false }: ToolsTabsProps) {
  return <ToolsPanel agentId={agentId} managed={managed} />;
}
