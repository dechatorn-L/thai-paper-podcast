import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { findActiveTurnIndex, formatBytes, formatTime } from "./utils";

describe("utils", () => {
  it("formats seconds and bytes cleanly", () => {
    expect(formatTime(0)).toBe("00:00");
    expect(formatTime(65.4)).toBe("01:05");
    expect(formatTime(null)).toBe("00:00");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(1_572_864)).toBe("1.50 MB");
  });

  it("finds active synced transcript turn index", () => {
    const turns = [
      { start_sec: 1.5, end_sec: 6.0 },
      { start_sec: 6.4, end_sec: 12.2 },
    ];
    expect(findActiveTurnIndex(turns, 0.5)).toBe(-1);
    expect(findActiveTurnIndex(turns, 3.0)).toBe(0);
    expect(findActiveTurnIndex(turns, 9.0)).toBe(1);
  });
});

describe("App Studio UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/health")) {
        return new Response(
          JSON.stringify({
            status: "ok",
            version: "0.1.0",
            ffmpeg: true,
            queue_backend: "local",
            tts_engine: "edge",
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/voices")) {
        return new Response(
          JSON.stringify([
            {
              id: "th-TH-PremwadeeNeural",
              label: "เปรมวดี (หญิง)",
              gender: "female",
              locale: "th-TH",
              description: "Host A",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/samples")) {
        return new Response(
          JSON.stringify([
            {
              id: "demo-1",
              title: "สรุปเปเปอร์ TTS Distillation",
              category: "AI Research Paper",
              description: "Demo",
              text: "บทคัดย่อ: งานวิจัยนี้ลด VRAM ลง 40%–70% และเร็วขึ้น 5.3x บนชุดข้อมูล 1,250 ประโยค",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/jobs") && !url.endsWith("/text")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
  });

  it("renders PodThai Studio and loads sample text on click", async () => {
    render(<App />);
    expect(screen.getByText("PodThai Studio")).toBeInTheDocument();

    const sampleBtn = await screen.findByRole("button", { name: "AI Research Paper" });
    fireEvent.click(sampleBtn);

    const textarea = screen.getByPlaceholderText(/วางบทคัดย่อเปเปอร์/i) as HTMLTextAreaElement;
    await waitFor(() => {
      expect(textarea.value).toContain("5.3x");
    });
  });

  it("shows validation error when submitting too short text", async () => {
    render(<App />);
    const submitBtn = screen.getByRole("button", { name: /สร้างพอดแคสต์ภาษาไทย/i });
    fireEvent.click(submitBtn);
    expect(await screen.findByText(/อย่างน้อย 20 ตัวอักษร/i)).toBeInTheDocument();
  });
});
