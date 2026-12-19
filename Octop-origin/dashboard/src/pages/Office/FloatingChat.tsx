/**
 * FloatingChat — compact agent chat docked at the bottom-right of the Office page.
 *
 * Uses the same dashboard chat WebSocket protocol and the same default
 * conversation thread (``<agent>:dashboard:<user>:dm``) as the main chat page,
 * and attaches the open WordCraft document + current selection to each turn so
 * the agent can edit the document while the user watches WordCraft refresh.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ChevronDown, Loader2, MessageSquare, SendHorizontal } from "lucide-react";

import { buildDashboardChatWsUrl } from "../../api/modules/wsChat";
import { useAgent } from "../../context/AgentContext";
import { useCurrentUser } from "../../hooks/useCurrentUser";
import {
  getActiveWordCraftDoc,
  readActiveWordCraftSelection,
} from "../../utils/activeWordCraftDoc";

interface ChatItem {
  id: string;
  role: "user" | "assistant" | "error";
  text: string;
}

interface Frame {
  type?: string;
  content?: unknown;
  message?: unknown;
  error?: unknown;
  name?: unknown;
  tool_call?: { name?: unknown };
  tool_call_chunks?: Array<{ name?: unknown }>;
  tool_call_chunk?: { name?: unknown };
}

function frameToolName(frame: Frame): string {
  const candidates = [
    frame.name,
    frame.tool_call?.name,
    frame.tool_call_chunks?.[0]?.name,
    frame.tool_call_chunk?.name,
  ];
  for (const item of candidates) {
    if (typeof item === "string" && item.trim()) return item.trim();
  }
  return "";
}

export default function FloatingChat({ agentId }: { agentId: string }) {
  const { t } = useTranslation();
  const currentUser = useCurrentUser();
  const { agents } = useAgent();
  const agent = agents.find((item) => item.agent_id === agentId);
  const agentName = agent?.name || agentId;

  const [collapsed, setCollapsed] = useState(false);
  const [messages, setMessages] = useState<ChatItem[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");

  const wsRef = useRef<WebSocket | null>(null);
  const streamRef = useRef("");
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    return () => {
      try {
        wsRef.current?.close();
      } catch {
        /* ignore */
      }
    };
  }, []);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, status]);

  const finishTurn = useCallback((fallback?: string) => {
    const text = streamRef.current.trim() || fallback || "";
    streamRef.current = "";
    if (text) {
      setMessages((prev) => [
        ...prev,
        { id: `a-${Date.now()}`, role: "assistant", text },
      ]);
    }
    setBusy(false);
    setStatus("");
    wsRef.current = null;
  }, []);

  const send = useCallback(async () => {
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setMessages((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", text },
    ]);
    setBusy(true);
    setStatus(t("office.thinking", "正在思考…"));
    streamRef.current = "";

    let ws: WebSocket;
    try {
      ws = new WebSocket(buildDashboardChatWsUrl(agentId));
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          text: err instanceof Error ? err.message : String(err),
        },
      ]);
      setBusy(false);
      setStatus("");
      return;
    }
    wsRef.current = ws;

    ws.onopen = async () => {
      const payload: Record<string, unknown> = {
        type: "user_turn",
        text,
        messages: [{ role: "user", content: text }],
        mcp_servers: [],
        knowledge_base_ids: [],
        reasoning_mode: "auto",
        conversation_mode: "craft",
        hitl_policy: { mode: "ask" },
      };
      if (currentUser?.id) {
        payload.session_key = `${agentId}:dashboard:${currentUser.id}:dm`;
      }
      const activeDoc = getActiveWordCraftDoc();
      if (activeDoc && activeDoc.agentId === agentId) {
        payload.office_document = activeDoc.path;
        const selection = await readActiveWordCraftSelection(agentId);
        if (selection) payload.office_selection = selection;
      }
      try {
        ws.send(JSON.stringify(payload));
      } catch {
        /* onclose/onerror will surface it */
      }
    };

    ws.onmessage = (event) => {
      let frame: Frame;
      try {
        frame = JSON.parse(String(event.data)) as Frame;
      } catch {
        return;
      }
      const type = String(frame.type || "");
      if (type === "token") {
        streamRef.current += String(frame.content || "");
        setStatus("");
        return;
      }
      if (type === "tool_call_chunk") {
        const tool = frameToolName(frame);
        if (tool) {
          setStatus(
            t("office.toolRunning", "正在使用工具：{{name}}", { name: tool }),
          );
        } else {
          setStatus(t("office.thinking", "正在思考…"));
        }
        return;
      }
      if (type === "error" || type === "turn.failed") {
        const message = String(
          frame.message || frame.error || t("office.chatError", "对话失败"),
        );
        const partial = streamRef.current.trim();
        streamRef.current = "";
        setMessages((prev) => [
          ...prev,
          ...(partial
            ? [{ id: `a-${Date.now()}`, role: "assistant" as const, text: partial }]
            : []),
          { id: `e-${Date.now()}`, role: "error", text: message },
        ]);
        setBusy(false);
        setStatus("");
        wsRef.current = null;
        try {
          ws.close();
        } catch {
          /* ignore */
        }
        return;
      }
      if (type === "turn.ended") {
        finishTurn();
        try {
          ws.close();
        } catch {
          /* ignore */
        }
      }
    };

    ws.onerror = () => {
      if (wsRef.current !== ws) return;
      wsRef.current = null;
      setBusy(false);
      setStatus("");
      setMessages((prev) => [
        ...prev,
        {
          id: `e-${Date.now()}`,
          role: "error",
          text: t("office.wsConnectFailed", "连接失败，请重试"),
        },
      ]);
    };

    ws.onclose = () => {
      if (wsRef.current !== ws) return;
      if (streamRef.current.trim()) {
        finishTurn();
      } else {
        wsRef.current = null;
        setBusy(false);
        setStatus("");
      }
    };
  }, [agentId, busy, currentUser?.id, finishTurn, input, t]);

  if (collapsed) {
    return (
      <button
        type="button"
        data-testid="office-floating-chat-open"
        onClick={() => setCollapsed(false)}
        style={{
          position: "fixed",
          right: 20,
          bottom: 20,
          zIndex: 1300,
          display: "inline-flex",
          alignItems: "center",
          gap: 8,
          padding: "10px 14px",
          borderRadius: 999,
          border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
          background: "var(--fn-bg-elevated, #fff)",
          color: "var(--fn-text, #111827)",
          boxShadow: "0 8px 24px rgba(0, 0, 0, 0.22)",
          cursor: "pointer",
          fontSize: 13,
          fontWeight: 600,
        }}
      >
        <MessageSquare size={16} />
        {agentName}
      </button>
    );
  }

  return (
    <div
      data-testid="office-floating-chat"
      style={{
        position: "fixed",
        right: 20,
        bottom: 20,
        zIndex: 1300,
        width: "min(380px, calc(100vw - 32px))",
        height: "min(480px, 62vh)",
        display: "flex",
        flexDirection: "column",
        borderRadius: 12,
        overflow: "hidden",
        background: "var(--fn-bg-elevated, #fff)",
        color: "var(--fn-text, #111827)",
        border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
        boxShadow: "0 12px 36px rgba(0, 0, 0, 0.28)",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          padding: "10px 12px",
          borderBottom: "1px solid var(--fn-border, rgba(0,0,0,0.08))",
          fontWeight: 600,
          fontSize: 13,
          flexShrink: 0,
        }}
      >
        <MessageSquare size={15} />
        <span
          style={{
            minWidth: 0,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          }}
          title={agentName}
        >
          {agentName}
        </span>
        <button
          type="button"
          onClick={() => setCollapsed(true)}
          aria-label={t("office.minimizeChat", "收起聊天")}
          title={t("office.minimizeChat", "收起聊天")}
          style={{
            marginLeft: "auto",
            border: 0,
            background: "transparent",
            color: "inherit",
            cursor: "pointer",
            display: "inline-flex",
            padding: 4,
            borderRadius: 6,
          }}
        >
          <ChevronDown size={16} />
        </button>
      </div>

      <div
        ref={listRef}
        style={{
          flex: 1,
          minHeight: 0,
          overflowY: "auto",
          padding: "10px 12px",
          display: "flex",
          flexDirection: "column",
          gap: 8,
          fontSize: 13,
          lineHeight: 1.55,
        }}
      >
        {messages.length === 0 && (
          <div
            style={{
              color: "var(--fn-text-tertiary, rgba(0,0,0,0.45))",
              fontSize: 12,
              padding: "4px 2px",
            }}
          >
            {t(
              "office.chatHint",
              "可直接让 AI 修改当前文档；在 WordCraft 里选中文字后，也可以让它改写选中部分。",
            )}
          </div>
        )}
        {messages.map((item) => (
          <div
            key={item.id}
            style={{
              alignSelf: item.role === "user" ? "flex-end" : "flex-start",
              maxWidth: "92%",
              padding: "7px 10px",
              borderRadius: 10,
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
              background:
                item.role === "user"
                  ? "var(--fn-color-primary, #1677ff)"
                  : item.role === "error"
                    ? "rgba(255,77,79,0.12)"
                    : "var(--fn-bg-layout, #f3f4f6)",
              color:
                item.role === "user"
                  ? "#fff"
                  : item.role === "error"
                    ? "#cf1322"
                    : "inherit",
            }}
          >
            {item.text}
          </div>
        ))}
        {busy && (
          <div
            style={{
              alignSelf: "flex-start",
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              color: "var(--fn-text-tertiary, rgba(0,0,0,0.45))",
              fontSize: 12,
            }}
          >
            <Loader2 size={13} className="octop-spin" />
            <span>{status || t("office.thinking", "正在思考…")}</span>
          </div>
        )}
      </div>

      <div
        style={{
          display: "flex",
          alignItems: "flex-end",
          gap: 8,
          padding: "8px 10px",
          borderTop: "1px solid var(--fn-border, rgba(0,0,0,0.08))",
          flexShrink: 0,
        }}
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              void send();
            }
          }}
          placeholder={t("office.chatPlaceholder", "让 AI 修改当前文档…")}
          rows={2}
          style={{
            flex: 1,
            resize: "none",
            border: "1px solid var(--fn-border, rgba(0,0,0,0.12))",
            borderRadius: 8,
            padding: "6px 8px",
            background: "var(--fn-bg-container, #fff)",
            color: "inherit",
            font: "inherit",
            fontSize: 13,
            lineHeight: 1.45,
            outline: "none",
            minHeight: 42,
            maxHeight: 120,
          }}
        />
        <button
          type="button"
          onClick={() => void send()}
          disabled={busy || !input.trim()}
          aria-label={t("common.send", "发送")}
          title={t("common.send", "发送")}
          style={{
            width: 36,
            height: 36,
            borderRadius: 8,
            border: 0,
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: busy || !input.trim() ? "not-allowed" : "pointer",
            opacity: busy || !input.trim() ? 0.5 : 1,
            background: "var(--fn-color-primary, #1677ff)",
            color: "#fff",
            flexShrink: 0,
          }}
        >
          <SendHorizontal size={16} />
        </button>
      </div>
    </div>
  );
}
