import { useCallback, useEffect, useRef } from "react";
import { fetchJob, subscribeJobEvents } from "../api";
import type { JobDetail } from "../types";

/**
 * Monitors an active podcast job via SSE with automatic polling fallback.
 * Cleans up open EventSource/timers automatically when switching jobs or unmounting.
 */
export function useJobMonitor(
  onUpdate: (updater: (prev: JobDetail | null) => JobDetail | null) => void,
  onTerminal: () => void,
) {
  const unsubRef = useRef<(() => void) | null>(null);

  const attach = useCallback(
    (jobId: string) => {
      unsubRef.current?.();
      let pollTimer: number | null = null;

      const syncFull = async () => {
        try {
          const detail = await fetchJob(jobId);
          // The user may have closed this job or opened another one while it was running.
          onUpdate((prev) => (prev?.id === jobId ? detail : prev));
          if (detail.status === "completed" || detail.status === "failed") {
            if (pollTimer) window.clearInterval(pollTimer);
            onTerminal();
          }
        } catch {
          // ignore transient poll error
        }
      };

      const startFallbackPolling = () => {
        if (pollTimer) return;
        pollTimer = window.setInterval(() => void syncFull(), 900);
      };

      const closeSse =
        typeof EventSource !== "undefined"
          ? subscribeJobEvents(
              jobId,
              (evt) => {
                onUpdate((prev) =>
                  prev && prev.id === evt.job_id
                    ? {
                        ...prev,
                        status: evt.status,
                        progress: evt.progress,
                        stage_message: evt.stage_message,
                        error: evt.error,
                      }
                    : prev,
                );
                if (evt.status === "completed" || evt.status === "failed") {
                  void syncFull();
                }
              },
              startFallbackPolling,
            )
          : null;

      if (!closeSse) startFallbackPolling();

      unsubRef.current = () => {
        closeSse?.();
        if (pollTimer) window.clearInterval(pollTimer);
      };
    },
    [onTerminal, onUpdate],
  );

  useEffect(() => () => unsubRef.current?.(), []);

  return attach;
}
