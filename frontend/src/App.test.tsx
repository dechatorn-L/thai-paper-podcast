import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { LibraryPanel } from "./components/LibraryPanel";
import type { JobDetail } from "./types";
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
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/voices")) {
        return new Response(
          JSON.stringify([
            {
              id: "en-US-AvaMultilingualNeural",
              label: "เอวา (หญิง)",
              gender: "female",
              locale: "th-TH",
              description: "Host A",
              engine: "edge",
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
              model: "en-US-AvaMultilingualNeural",
              description: "Cloud free",
              voices: [
                {
                  id: "en-US-AvaMultilingualNeural",
                  label: "เอวา (หญิง)",
                  gender: "female",
                  locale: "th-TH",
                  description: "Host A",
                  engine: "edge",
                },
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

  it("offers only TTS engines every deployment has, and the Active Recall toggle", async () => {
    render(<App />);
    const engineSelect = screen.getByLabelText("TTS Engine") as HTMLSelectElement;
    expect(Array.from(engineSelect.options, (o) => o.value)).toEqual(["edge", "mock"]);

    fireEvent.click(screen.getByText("ตั้งค่าเพิ่มเติม"));
    expect(await screen.findByLabelText(/เสียง พี่มิน/)).toHaveValue("en-US-AvaMultilingualNeural");

    const recallLabel = screen.getByText(/Active Recall Mode/i);
    expect(recallLabel).toBeInTheDocument();
  });

  it("forgets the API key when the script provider changes", () => {
    render(<App />);
    fireEvent.click(screen.getByText("ตั้งค่าเพิ่มเติม"));
    const provider = screen.getByLabelText("ระบบเขียนสคริปต์");
    fireEvent.change(provider, { target: { value: "gemini" } });
    fireEvent.change(screen.getByLabelText("LLM API Key"), { target: { value: "gemini-key" } });
    fireEvent.change(screen.getByLabelText("Model name"), { target: { value: "gemini-x" } });

    fireEvent.change(provider, { target: { value: "openai_compatible" } });
    expect(screen.getByLabelText("LLM API Key")).toHaveValue("");
    expect(screen.getByLabelText("Model name")).toHaveValue("");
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

  it("offers the source code on every tab, as the AGPL asks", () => {
    render(<App />);
    const main = within(screen.getByRole("navigation", { name: "เมนูหลัก" }));
    for (const tab of main.getAllByRole("button")) {
      fireEvent.click(tab);
      expect(screen.getByRole("link", { name: /ซอร์สโค้ด.*AGPL-3\.0/ })).toHaveAttribute(
        "href",
        "https://github.com/dechatorn-L/thai-paper-podcast",
      );
    }
  });

  describe("episodes", () => {
    const now = new Date().toISOString();
    const episode = (over: Partial<JobDetail> = {}): JobDetail => ({
      id: "job-1",
      title: "ตอนเดิม",
      source_name: "paper.pdf",
      source_type: "pdf",
      status: "completed",
      progress: 100,
      stage_message: "",
      error: null,
      config: {},
      source_excerpt: "",
      preprocess_summary: {},
      preprocess_chunks: [],
      script_turns: [
        {
          index: 0,
          speaker_id: "host_a",
          speaker_name: "พี่มิน",
          voice: "v",
          raw_text: "บทเดิม",
          tts_text: "บทเดิม",
          chunks: ["บทเดิม"],
          start_sec: 0,
          end_sec: 5,
          duration_sec: 5,
          turn_kind: "dialogue",
        },
      ],
      audio_url: "/api/jobs/job-1/audio",
      audio_duration_sec: 5,
      audio_size_bytes: 1000,
      metrics: null,
      created_at: now,
      updated_at: now,
      ...over,
    });
    const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

    /** Answer some requests differently from the defaults above. */
    function mockApi(answer: (url: string, init?: RequestInit) => Response | undefined) {
      const defaults = vi.mocked(globalThis.fetch).getMockImplementation()!;
      vi.mocked(globalThis.fetch).mockImplementation(
        async (input, init) => answer(String(input), init) ?? defaults(input, init),
      );
    }

    const pdf = (name: string) => new File(["%PDF"], name, { type: "application/pdf" });
    const addPdf = (container: HTMLElement, name: string) =>
      fireEvent.change(container.querySelector('input[type="file"]')!, {
        target: { files: [pdf(name)] },
      });
    const titleInput = () => screen.getByLabelText("ชื่อตอนพอดแคสต์");
    const newEpisode = () =>
      fireEvent.click(screen.getAllByRole("button", { name: "สร้างตอนใหม่" })[0]);

    it("says why re-synthesis failed, keeps the edits and leaves the settings to the server", async () => {
      const sent: unknown[] = [];
      mockApi((url, init) => {
        if (url.endsWith("/resynthesize")) {
          sent.push(JSON.parse(String(init?.body)));
          return reply({ detail: "คิวงานไม่พร้อม" }, 503);
        }
        if (url.endsWith("/api/jobs/job-1")) return reply(episode());
        if (url.includes("/api/jobs?")) return reply([episode()]);
      });
      render(<App />);
      fireEvent.click(await screen.findByRole("button", { name: /ตอนเดิม/ }));
      fireEvent.click(await screen.findByRole("button", { name: "แก้ไขสคริปต์" }));
      fireEvent.change(screen.getByLabelText("แก้ไขบทพูดช่วงที่ 1"), { target: { value: "บทใหม่" } });
      fireEvent.click(screen.getByRole("button", { name: "สังเคราะห์เสียงใหม่" }));

      expect(await screen.findByRole("alert")).toHaveTextContent("คิวงานไม่พร้อม");
      expect(screen.getByLabelText("แก้ไขบทพูดช่วงที่ 1")).toHaveValue("บทใหม่");
      expect(Object.keys(sent[0] as object).sort()).toEqual(["title", "turns"]);

      fireEvent.click(screen.getByRole("button", { name: "ปิดข้อความนี้" }));
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("says why an episode could not be opened or deleted, until the user moves on", async () => {
      mockApi((url, init) => {
        if (url.endsWith("/api/jobs/job-1")) {
          return init?.method === "DELETE"
            ? reply({ detail: "ลบไฟล์เสียงไม่ได้" }, 502)
            : reply({ detail: "ไม่พบงานพอดแคสต์ที่ระบุ" }, 404);
        }
        if (url.includes("/api/jobs?")) return reply([episode()]);
      });
      render(<App />);
      fireEvent.click(screen.getByRole("button", { name: /คลัง & RSS Feed/ }));
      fireEvent.click(await screen.findByRole("button", { name: "เปิดฟัง" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("ไม่พบงานพอดแคสต์ที่ระบุ");

      fireEvent.click(screen.getByRole("button", { name: "ลบตอน ตอนเดิม" }));
      fireEvent.click(screen.getByRole("button", { name: "ยืนยันลบ" }));
      await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("ลบไฟล์เสียงไม่ได้"));

      fireEvent.click(screen.getByRole("button", { name: "Podcast Studio" }));
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("names the episode after the current file until the user types a title", async () => {
      const { container } = render(<App />);
      fireEvent.click(await screen.findByRole("button", { name: "AI Research Paper" }));
      expect(titleInput()).toHaveValue("สรุปเปเปอร์ TTS Distillation");

      fireEvent.click(screen.getByRole("tab", { name: "อัปโหลด PDF" }));
      addPdf(container, "A.pdf");
      expect(titleInput()).toHaveValue("A");
      addPdf(container, "B.pdf");
      expect(titleInput()).toHaveValue(""); // one file's name would be wrong for a comparison
      fireEvent.click(screen.getByRole("button", { name: "ลบไฟล์ A.pdf" }));
      expect(titleInput()).toHaveValue("B");

      fireEvent.change(titleInput(), { target: { value: "ชื่อของฉัน" } });
      fireEvent.click(screen.getByRole("button", { name: "ลบไฟล์ B.pdf" }));
      addPdf(container, "C.pdf");
      expect(titleInput()).toHaveValue("ชื่อของฉัน");
    });

    it.each([
      ["clears the file and title of a finished episode", "completed", "", 0],
      ["keeps them when the episode failed", "failed", "ชื่อของฉัน", 1],
    ] as const)("%s", async (_name, status, title, files) => {
      const created = episode({ id: "job-2", status, error: status === "failed" ? "พัง" : null });
      const titles: string[] = [];
      mockApi((url, init) => {
        if (!url.endsWith("/api/jobs/pdf")) return undefined;
        titles.push(JSON.parse(String((init?.body as FormData).get("config_json"))).title);
        return reply(created);
      });
      const { container } = render(<App />);
      fireEvent.click(screen.getByRole("tab", { name: "อัปโหลด PDF" }));
      addPdf(container, "A.pdf");
      fireEvent.change(titleInput(), { target: { value: "ชื่อของฉัน" } });

      // Opening another page does not throw away a draft.
      fireEvent.click(screen.getByRole("button", { name: /คลัง & RSS Feed/ }));
      newEpisode();
      fireEvent.click(screen.getByRole("button", { name: "สร้างพอดแคสต์ภาษาไทย" }));

      await screen.findByText("#job-2");
      expect(titles).toEqual(["ชื่อของฉัน"]);
      newEpisode();
      expect(titleInput()).toHaveValue(title);
      expect(screen.queryAllByText("A.pdf")).toHaveLength(files);
    });

    it("tells the listener how many scanned pages are missing", async () => {
      const metrics = {
        total_duration_sec: 1,
        audio_duration_sec: 5,
        real_time_factor: 0.2,
        total_chunks: 1,
        total_turns: 1,
        llm_used: "local_extractive",
        llm_fallback_triggered: false,
        tts_engine_used: "edge",
        ocr_pages_count: 12,
        unread_pages_count: 18,
        source_pages: 30,
        source_chars: 100,
        stages: [],
      };
      mockApi((url) => {
        if (url.endsWith("/api/jobs/job-1")) return reply(episode({ metrics }));
        if (url.includes("/api/jobs?")) return reply([episode()]);
      });
      render(<App />);
      fireEvent.click(await screen.findByRole("button", { name: /ตอนเดิม/ }));
      expect(await screen.findByText(/18 จาก 30 หน้า/)).toBeInTheDocument();
    });
  });
});
