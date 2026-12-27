"""Standards-compliant RSS 2.0 + iTunes Podcast XML feed builder for mobile podcast apps."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.utils import format_datetime
from urllib.parse import quote
from xml.etree import ElementTree as ET

from app.models import JobDetail, JobStatus

ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ATOM_NS = "http://www.w3.org/2005/Atom"

# ElementTree writes these as they are, and one of them makes the whole feed unreadable.
_NOT_ALLOWED_IN_XML_RE = re.compile(r"[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

ET.register_namespace("itunes", ITUNES_NS)
ET.register_namespace("atom", ATOM_NS)


def _format_itunes_duration(seconds: float | None) -> str:
    total = max(0, int(round(seconds or 0)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def build_podcast_rss_xml(
    *,
    episodes: list[JobDetail],
    base_url: str,
    feed_path: str = "/api/rss.xml",
    audio_token: str = "",
    channel_title: str = "PodThai Studio — Thai Study Podcast",
    channel_description: str = (
        "Private AI-generated Thai study & research paper podcasts from PodThai Studio "
        "with protected-span Thai TTS normalization and -16 LUFS mastering."
    ),
) -> str:
    clean_base = base_url.rstrip("/")
    feed_url = f"{clean_base}{feed_path}"

    rss = ET.Element("rss", attrib={"version": "2.0"})
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = channel_title
    ET.SubElement(channel, "link").text = clean_base
    ET.SubElement(channel, "description").text = channel_description
    ET.SubElement(channel, "language").text = "th"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(datetime.now(UTC))
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        attrib={"href": feed_url, "rel": "self", "type": "application/rss+xml"},
    )
    ET.SubElement(channel, f"{{{ITUNES_NS}}}author").text = "PodThai Studio"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}explicit").text = "false"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}category", attrib={"text": "Education"})

    for ep in episodes:
        if ep.status != JobStatus.COMPLETED or not ep.audio_url:
            continue
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = ep.title
        audio_abs = (
            ep.audio_url if ep.audio_url.startswith("http") else f"{clean_base}{ep.audio_url}"
        )
        if audio_token:  # lets a podcast app fetch audio when the app has a password
            audio_abs += f"?token={quote(audio_token, safe='')}"
        desc_parts = [f"Source: {ep.source_name}"]
        if ep.source_excerpt:
            desc_parts.append(ep.source_excerpt[:280])
        ET.SubElement(item, "description").text = " — ".join(desc_parts)
        guid = ET.SubElement(item, "guid", attrib={"isPermaLink": "false"})
        guid.text = f"podthai-episode-{ep.id}"
        pub_dt = ep.created_at if ep.created_at.tzinfo else ep.created_at.replace(tzinfo=UTC)
        ET.SubElement(item, "pubDate").text = format_datetime(pub_dt)
        ET.SubElement(
            item,
            "enclosure",
            attrib={
                "url": audio_abs,
                "length": str(ep.audio_size_bytes or 0),
                "type": "audio/mpeg",
            },
        )
        ET.SubElement(item, f"{{{ITUNES_NS}}}duration").text = _format_itunes_duration(
            ep.audio_duration_sec
        )
        ET.SubElement(item, f"{{{ITUNES_NS}}}summary").text = (
            ep.source_excerpt[:240] or ep.source_name
        )

    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return _NOT_ALLOWED_IN_XML_RE.sub("", xml_bytes.decode("utf-8"))
