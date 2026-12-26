import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { LibraryPanel } from "./components/LibraryPanel";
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
    window.localStorage.clear();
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
            storage_backend: "local",
            voicestudio_available: true,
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
              engine: "edge",
            },
            {
              id: "Taokon TK",
              label: "Taokon TK (VoiceStudio · VoxCPM2)",
              gender: "neutral",
              locale: "th-TH",
              description: "Local GPU",
              engine: "voicestudio",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/tts/engines")) {
        return new Response(
          JSON.stringify([
            {
              id: "edge",
              label: "Microsoft Edge Neural TTS",
              available: true,
              model: "th-TH-PremwadeeNeural",
              description: "Cloud free",
              voices: [
                {
                  id: "th-TH-PremwadeeNeural",
                  label: "เปรมวดี (หญิง)",
                  gender: "female",
                  locale: "th-TH",
                  description: "Host A",
                  engine: "edge",
                },
              ],
            },
            {
              id: "voicestudio",
              label: "VoiceStudio Local GPU TTS",
              available: true,
              model: "voxcpm2",
              description: "Local GPU",
              voices: [
                {
                  id: "Taokon TK",
                  label: "Taokon TK (VoiceStudio · VoxCPM2)",
                  gender: "neutral",
                  locale: "th-TH",
                  description: "Local Thai GPU",
                  engine: "voicestudio",
                },
              ],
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
      if (url.endsWith("/api/rss/info")) {
        return new Response(
          JSON.stringify({
            feed_url: "http://localhost:8000/api/rss.xml",
            private_token_enabled: false,
            episode_count: 2,
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/pronunciations")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/api/preprocess/preview")) {
        return new Response(
          JSON.stringify({
            cleaned_text: "test",
            normalized_text: "test",
            chunks: [],
            stats: {
              raw_chars: 4,
              cleaned_chars: 4,
              normalized_chars: 4,
              paragraph_count: 1,
              chunk_count: 0,
              protected_spans_count: 0,
              avg_chunk_chars: 0,
              max_chunk_chars: 0,
            },
          }),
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
    expect(screen.getByRole("heading", { name: "PodThai Studio" })).toBeInTheDocument();

    const sampleBtn = await screen.findByRole("button", { name: "AI Research Paper" });
    fireEvent.click(sampleBtn);

    const textarea = screen.getByPlaceholderText(/วางบทคัดย่อเปเปอร์/i) as HTMLTextAreaElement;
    await waitFor(() => {
      expect(textarea.value).toContain("5.3x");
    });
  });

  it("exposes VoiceStudio VoxCPM2 TTS selector and Active Recall toggle", async () => {
    render(<App />);
    const engineSelect = screen.getByLabelText("TTS Engine") as HTMLSelectElement;
    expect(engineSelect).toBeInTheDocument();
    fireEvent.change(engineSelect, { target: { value: "voicestudio" } });
    expect(engineSelect.value).toBe("voicestudio");

    const recallLabel = screen.getByText(/Active Recall Mode/i);
    expect(recallLabel).toBeInTheDocument();
  });

  it("tells the owner where to put the RSS token instead of linking to a feed that would be refused", () => {
    render(
      <LibraryPanel
        jobs={[]}
        activeJobId={null}
        rssInfo={{
          feed_url: "http://localhost:8000/api/rss/YOUR_TOKEN.xml",
          private_token_enabled: true,
          episode_count: 0,
        }}
        onSelectJob={vi.fn()}
        onDeleteJob={vi.fn()}
      />,
    );
    expect(screen.getByText(/RSS_FEED_TOKEN/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /XML/i })).not.toBeInTheDocument();
  });

  it("renders Private RSS Feed panel in Library tab and Pronunciation Dictionary in Inspector tab", async () => {
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /คลัง & RSS Feed/i }));
    expect(await screen.findByText(/Private Podcast RSS Feed/i)).toBeInTheDocument();
    const xmlLink = screen.getByRole("link", { name: /XML/i });
    expect(xmlLink).toHaveAttribute("href", "http://localhost:8000/api/rss.xml");

    fireEvent.click(screen.getByRole("button", { name: /Thai NLP & พจนานุกรม/i }));
    const dictMatches = await screen.findAllByText(/พจนานุกรมคำอ่านเฉพาะทาง/i);
    expect(dictMatches.length).toBeGreaterThanOrEqual(1);
  });

  it("shows validation error when submitting too short text", async () => {
    render(<App />);
    const submitBtn = screen.getByRole("button", { name: /สร้างพอดแคสต์ภาษาไทย/i });
    fireEvent.click(submitBtn);
    expect(await screen.findByText(/อย่างน้อย 20 ตัวอักษร/i)).toBeInTheDocument();
  });

  it("lets users set a custom episode title and requires confirmation before deleting from library", async () => {
    const deleteSpy = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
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
      if (url.endsWith("/api/jobs/job-1") && init?.method === "DELETE") {
        deleteSpy();
        return new Response(JSON.stringify({ deleted: true }), { status: 200 });
      }
      if (url.includes("/api/jobs")) {
        return new Response(
          JSON.stringify([
            {
              id: "job-1",
              title: "สรุปเปเปอร์ NLP ภาษาไทย",
              source_name: "paper.pdf",
              source_type: "pdf",
              status: "completed",
              progress: 100,
              stage_message: "เสร็จสิ้น",
              mode: "duo",
              audio_url: "/api/jobs/job-1/audio",
              audio_duration_sec: 95,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ]),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/rss/info")) {
        return new Response(
          JSON.stringify({
            feed_url: "http://localhost:8000/api/rss.xml",
            private_token_enabled: false,
            episode_count: 1,
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    render(<App />);
    const titleInput = screen.getByLabelText(/ชื่อตอนพอดแคสต์/i) as HTMLInputElement;
    fireEvent.change(titleInput, { target: { value: "ตอนพิเศษสรุปสอบ" } });
    expect(titleInput.value).toBe("ตอนพิเศษสรุปสอบ");

    fireEvent.click(screen.getByRole("button", { name: /คลัง & RSS Feed/i }));
    const deleteBtn = await screen.findByRole("button", { name: /ลบตอน สรุปเปเปอร์ NLP ภาษาไทย/i });
    fireEvent.click(deleteBtn);

    // Must not delete immediately before confirming
    expect(deleteSpy).not.toHaveBeenCalled();
    const confirmBtn = screen.getByRole("button", { name: "ยืนยันลบ" });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledTimes(1);
    });
  });

  it("toggles UI language between TH and EN and simplifies Pronunciation Inspector with progressive disclosure", async () => {
    render(<App />);

    // Switch to English via the first EN toggle button
    const enButtons = screen.getAllByRole("button", { name: /^en$/i });
    fireEvent.click(enButtons[0]);
    expect(screen.getByRole("heading", { name: "Create a Podcast" })).toBeInTheDocument();

    // Open Pronunciation & NLP tab and verify advanced chunking stays collapsed by default
    fireEvent.click(screen.getByRole("button", { name: /Pronunciation & NLP/i }));
    expect(await screen.findByText(/Custom Pronunciation Dictionary/i)).toBeInTheDocument();
    const advancedBtn = screen.getByRole("button", {
      name: /Advanced chunking & pipeline details/i,
    });
    expect(advancedBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(advancedBtn);
    expect(advancedBtn).toHaveAttribute("aria-expanded", "true");

    // Switch back to Thai
    const thButtons = screen.getAllByRole("button", { name: /^th$/i });
    fireEvent.click(thButtons[0]);
    expect(await screen.findByText(/พจนานุกรมคำอ่านเฉพาะทาง/i)).toBeInTheDocument();
  });
});
