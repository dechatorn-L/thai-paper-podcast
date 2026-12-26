import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JobDetail } from "../types";
import { useJobMonitor } from "./useJobMonitor";

const job = (id: string, status: string) => ({ id, status }) as JobDetail;

describe("useJobMonitor", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("updates the job on screen but never replaces a different or closed one", async () => {
    vi.useFakeTimers();
    vi.spyOn(globalThis, "fetch").mockImplementation(
      async () => new Response(JSON.stringify(job("old", "completed")), { status: 200 }),
    );
    const onUpdate = vi.fn();
    const onTerminal = vi.fn();
    const { result } = renderHook(() => useJobMonitor(onUpdate, onTerminal));

    result.current("old");
    await vi.advanceTimersByTimeAsync(1000); // jsdom has no EventSource, so the hook polls

    // The library still refreshes when a background job finishes.
    expect(onTerminal).toHaveBeenCalledTimes(1);
    const updater = onUpdate.mock.calls[0][0] as (prev: JobDetail | null) => JobDetail | null;
    expect(updater(job("old", "queued"))?.status).toBe("completed");
    expect(updater(null)).toBeNull();
    expect(updater(job("new", "queued"))?.id).toBe("new");
  });
});
