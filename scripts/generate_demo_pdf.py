"""Generate a clean multi-page Thai/English sample PDF with proper Thai Unicode embedding."""

from __future__ import annotations

import html
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import pymupdf  # noqa: E402
from app.services.pdf_extractor import extract_text_from_pdf_path  # noqa: E402
from app.services.samples import SAMPLE_DOCUMENTS  # noqa: E402
from app.services.thai_text_engine import clean_document_text  # noqa: E402


def _pick_clean_thai_font(archive: pymupdf.Archive) -> str:
    """Pick a local Thai font whose ToUnicode CMap round-trips Thai tone marks cleanly."""
    probe = "บทคัดย่อ ความหน่วงต่ำ งานวิจัยนี้เพื่อลด 5.3x สำหรับโมเดลสังเคราะห์เสียง"
    candidates = [
        ("THSarabunIT9", "THSarabunIT๙.ttf"),
        ("Angsana", "angsana.ttc"),
        ("Cordia", "cordia.ttc"),
        ("Leelawadee", "leelawad.ttf"),
        ("Tahoma", "tahoma.ttf"),
    ]
    for family, filename in candidates:
        if not (Path("C:/Windows/Fonts") / filename).exists():
            continue
        doc = pymupdf.open()
        page = doc.new_page()
        css = f"""
        @font-face {{ font-family: '{family}'; src: url('{filename}'); }}
        p {{ font-family: '{family}'; font-size: 14pt; }}
        """
        page.insert_htmlbox(pymupdf.Rect(40, 40, 520, 200), f"<p>{probe}</p>", css=css, archive=archive)
        out = clean_document_text(page.get_text("text"))
        doc.close()
        if "บทคัดย่อ" in out and "ความหน่วงต่ำ" in out and "งานวิจัยนี้เพื่อลด" in out:
            print(f"Selected crisp Thai font: {family} ({filename})")
            return f"@font-face {{ font-family: 'DemoThai'; src: url('{filename}'); }}"

    return "@font-face { font-family: 'DemoThai'; src: url('tahoma.ttf'); }"


def main() -> None:
    out_dir = ROOT / "samples"
    out_dir.mkdir(exist_ok=True)
    out_pdf = out_dir / "demo-thai-ai-paper.pdf"

    archive = pymupdf.Archive("C:/Windows/Fonts")
    font_face_css = _pick_clean_thai_font(archive)

    sample = SAMPLE_DOCUMENTS[0]
    paras = sample.text.split("\n\n")
    chunks = [paras[:2], paras[2:4], paras[4:]]

    css = f"""
    {font_face_css}
    * {{ font-family: 'DemoThai', sans-serif; color: #111827; }}
    h1 {{ font-size: 16pt; margin-bottom: 10pt; }}
    p {{ font-size: 13pt; line-height: 1.55; margin-bottom: 10pt; }}
    .hdr {{ font-size: 9pt; color: #64748b; }}
    .ftr {{ font-size: 9pt; color: #64748b; text-align: center; }}
    """

    doc = pymupdf.open()
    for idx, group in enumerate(chunks, start=1):
        page = doc.new_page()
        page.insert_htmlbox(
            pymupdf.Rect(50, 30, 545, 54),
            '<div class="hdr">PodThai Research Preprint Series 2026</div>',
            css=css,
            archive=archive,
        )
        body_html = (f"<h1>{html.escape(sample.title)}</h1>" if idx == 1 else "") + "".join(
            f"<p>{html.escape(p)}</p>" for p in group
        )
        page.insert_htmlbox(pymupdf.Rect(50, 68, 545, 760), body_html, css=css, archive=archive)
        page.insert_htmlbox(
            pymupdf.Rect(50, 785, 545, 815),
            f'<div class="ftr">Page {idx} of 3</div>',
            css=css,
            archive=archive,
        )

    doc.save(out_pdf)
    doc.close()

    extracted = extract_text_from_pdf_path(out_pdf)
    cleaned = clean_document_text(extracted.text)
    print("Generated:", out_pdf)
    print("Pages:", extracted.page_count, "Chars:", len(cleaned))
    print("Preview:", cleaned[:240])
    assert "บทคัดย่อ" in cleaned
    assert "5.3x" in cleaned
    assert "PodThai Research Preprint Series 2026" not in cleaned
    print("THAI_PDF_VERIFIED=OK")


if __name__ == "__main__":
    main()
