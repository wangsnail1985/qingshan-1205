import { useSearchParams } from "react-router-dom";

import { publicUrl } from "../../utils/publicUrl";
import WordCraftEditor from "../../components/WordCraftEditor";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import FloatingChat from "./FloatingChat";

/**
 * Office — WordCraft web editor entry (test-office branch).
 *
 * - ``/office`` — standalone WordCraft (local files, browser open/save).
 * - ``/office?agent=<id>&file=<path>`` — opens a workspace .docx in WordCraft
 *   through the ``?host=parent`` bridge and floats the agent chat at the
 *   bottom-right so AI edits land in the open document.
 */
export default function OfficePage() {
  const [params] = useSearchParams();
  const currentUser = useCurrentUser();
  const agentId = (params.get("agent") || "").trim();
  const filePath = (params.get("file") || "").trim();

  if (agentId && filePath) {
    return (
      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
          background: "var(--fn-bg-layout, #f5f5f5)",
          position: "relative",
        }}
      >
        <WordCraftEditor
          agentId={agentId}
          path={filePath}
          author={currentUser?.username}
        />
        <FloatingChat agentId={agentId} />
      </div>
    );
  }

  const src = publicUrl("wordcraft/");
  return (
    <div
      style={{
        flex: 1,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
        background: "#e6e6e6",
      }}
    >
      <iframe
        title="WordCraft"
        src={src}
        style={{
          flex: 1,
          width: "100%",
          minHeight: 0,
          border: 0,
          display: "block",
        }}
        allow="fullscreen; clipboard-read; clipboard-write"
        allowFullScreen
      />
    </div>
  );
}
