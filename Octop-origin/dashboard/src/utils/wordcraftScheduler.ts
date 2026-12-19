/**
 * Single scheduler for the WordCraft-embed polling tasks (issue list §5.1).
 *
 * Replaces the three independent `setInterval` loops (editor stat+consistency
 * poll, UI-tweaks mask poll, file-ribbon theme check) with one master tick so
 * `uiInspect` round-trips are paced from one place. Tasks declare their run
 * interval; while the tab is hidden every task slows to `hiddenEveryMs`
 * (default: at least 2s) — the editor's old `document.hidden` skip is a
 * `skipHidden` task instead.
 */

type Task = {
  key: string;
  everyMs: number;
  fn: () => void;
  hiddenEveryMs?: number;
  skipHidden?: boolean;
};

const TICK_MS = 400;
const tasks = new Map<string, Task>();
const lastRun = new Map<string, number>();
let timer: number | null = null;

function tick(): void {
  const now = Date.now();
  const hidden = typeof document !== "undefined" && document.hidden;
  for (const task of tasks.values()) {
    if (hidden && task.skipHidden) continue;
    const every = hidden
      ? Math.max(task.hiddenEveryMs ?? 2000, task.everyMs, 2000)
      : task.everyMs;
    const last = lastRun.get(task.key) ?? 0;
    if (now - last >= every - 25) {
      lastRun.set(task.key, now);
      try {
        task.fn();
      } catch {
        /* a failing task must not kill the scheduler */
      }
    }
  }
}

function ensureTimer(): void {
  if (timer != null) return;
  timer = window.setInterval(tick, TICK_MS);
}

/** Register a periodic task; returns its unsubscribe function. */
export function scheduleWordcraftTask(options: {
  key: string;
  everyMs: number;
  fn: () => void;
  /** Interval while the tab is hidden; default: max(everyMs, 2000). */
  hiddenEveryMs?: number;
  /** Never run while the tab is hidden (old document.hidden skip). */
  skipHidden?: boolean;
}): () => void {
  tasks.set(options.key, {
    key: options.key,
    everyMs: options.everyMs,
    fn: options.fn,
    hiddenEveryMs: options.hiddenEveryMs,
    skipHidden: options.skipHidden,
  });
  lastRun.set(options.key, 0);
  ensureTimer();
  return () => {
    tasks.delete(options.key);
    lastRun.delete(options.key);
    if (tasks.size === 0 && timer != null) {
      window.clearInterval(timer);
      timer = null;
    }
  };
}
