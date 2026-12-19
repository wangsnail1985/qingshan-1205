import { publicUrl } from "../../utils/publicUrl";

/**
 * Office — WordCraft web editor entry (test-office branch).
 *
 * Standalone mode: the bundled WordCraft app opens/edits local files with the
 * browser's own file picker and Save downloads. Workspace-bound editing goes
 * through ``WordCraftEditor`` (``?host=parent`` bridge).
 */
export default function OfficePage() {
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
