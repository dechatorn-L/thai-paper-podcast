import http from "k6/http";
import { check, sleep } from "k6";
import { Trend, Rate } from "k6/metrics";

const previewLatency = new Trend("preprocess_preview_ms");
const jobSubmitLatency = new Trend("job_submit_ms");
const apiErrorRate = new Rate("api_errors");

export const options = {
  stages: [
    { duration: "10s", target: 10 },
    { duration: "20s", target: 25 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.02"],
    preprocess_preview_ms: ["p(95)<250"],
    job_submit_ms: ["p(95)<500"],
    api_errors: ["rate<0.02"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

const SAMPLE_TEXT =
  "บทคัดย่อ: งานวิจัยนี้นำเสนอ Knowledge Distillation สำหรับโมเดล TTS ภาษาไทย v2.1 " +
  "(ขนาด 45M พารามิเตอร์) เร็วขึ้น 5.3x ลด VRAM ลง 40%–70% ใช้เวลา 120ms บนการ์ด 16GB " +
  "โดยรักษาค่า SIM >= 0.89 และความซับซ้อน O(n log n) ต้นทุนลดจาก ฿1,500 เหลือ $12.50";

export default function () {
  const healthRes = http.get(`${BASE_URL}/health`);
  const okHealth = check(healthRes, { "health 200": (r) => r.status === 200 });
  if (!okHealth) apiErrorRate.add(1);

  const previewRes = http.post(
    `${BASE_URL}/api/preprocess/preview`,
    JSON.stringify({ text: SAMPLE_TEXT, max_chunk_chars: 140, strip_citations: true }),
    { headers: { "Content-Type": "application/json" } },
  );
  previewLatency.add(previewRes.timings.duration);
  const okPreview = check(previewRes, {
    "preview 200": (r) => r.status === 200,
    "preview chunks >= 1": (r) => JSON.parse(r.body).stats.chunk_count >= 1,
  });
  if (!okPreview) apiErrorRate.add(1);

  if (__ITER % 5 === 0) {
    const jobRes = http.post(
      `${BASE_URL}/api/jobs/text`,
      JSON.stringify({
        text: SAMPLE_TEXT,
        source_name: `k6-vu-${__VU}.txt`,
        config: {
          mode: "solo",
          length: "quick",
          add_intro_outro: false,
          tts_engine: "mock",
        },
      }),
      { headers: { "Content-Type": "application/json" } },
    );
    jobSubmitLatency.add(jobRes.timings.duration);
    const okJob = check(jobRes, { "job accepted 202": (r) => r.status === 202 });
    if (!okJob) apiErrorRate.add(1);
  }

  sleep(0.3);
}
