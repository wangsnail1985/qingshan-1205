import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import { publicUrl } from "../../utils/publicUrl";
import { useTheme } from "../../context/ThemeContext";
import WordCraftEditor from "../../components/WordCraftEditor";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import { ensureWordCraftBootstrap } from "../../utils/wordcraftBootstrap";
import { installWordCraftUiTweaks } from "../../utils/wordcraftUiTweaks";
import FloatingChat from "./FloatingChat";

function StandaloneWordCraft() {
  const { isDark } = useTheme();
  const isDarkRef = useRef(isDark);
  isDarkRef.current = isDark;
  const [ready, setReady] = useState(false);
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const cleanupRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let alive = true;
    void ensureWordCraftBootstrap().finally(() => {
      if (alive) setReady(true);
    });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    return () => {
      cleanupRef.current?.();
      cleanupRef.current = null;
    };
  }, []);

  const applyTheme = useCallback(() => {
    const win = iframeRef.current?.contentWindow as unknown as
      | {
          wordcraft?: {
            execute?: (
              command: string,
              params?: Record<string, unknown>,
            ) => Promise<unknown>;
          };
        }
      | null
      | undefined;
    const api = win?.wordcraft;
    if (!api?.execute) return;
    void Promise.resolve(
      api.execute("ui.theme", {
        value: isDarkRef.current ? "dark" : "light",
      }),
    ).catch(() => {});
  }, []);

  useEffect(() => {
    if (!ready) return;
    applyTheme();
  }, [applyTheme, isDark, ready]);

  const handleLoad = useCallback(() => {
    cleanupRef.current?.();
    cleanupRef.current = null;
    const el = iframeRef.current;
    if (!el) return;
    cleanupRef.current = installWordCraftUiTweaks(el, () => isDarkRef.current);
    applyTheme();
    window.setTimeout(applyTheme, 600);
  }, [applyTheme]);

  if (!ready) {
    return (
      <div
        style={{
          flex: 1,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          color: "var(--fn-text-tertiary, rgba(0,0,0,0.45))",
          fontSize: 13,
        }}
      >
        加载中…
      </div>
    );
  }

  return (
    <iframe
      ref={iframeRef}
      title="WordCraft"
      src={publicUrl("wordcraft/")}
      onLoad={handleLoad}
      style={{
        flex: 1,
        width: "100%",
        minHeight: 0,
        border: 0,
        display: "block",
        background: "#e6e6e6",
      }}
      allow="fullscreen; clipboard-read; clipboard-write"
      allowFullScreen
    />
  );
}

/**
 * Office — WordCraft web editor entry (test-office branch).
 *
 * - ``/office`` — standalone WordCraft (local files, browser open/save).
 * - ``/office?agent=<id>&file=<path>`` — opens a workspace .docx in WordCraft
 *   through the ``?host=parent`` bridge and floats the real chat page at the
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
      <StandaloneWordCraft />
    </div>
  );
}
