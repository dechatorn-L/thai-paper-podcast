"""Render an episode's script as Markdown or JSON for download."""

from __future__ import annotations

import json

from app.models import ScriptTurn

_KIND_BADGES = {
    "recall_question": " [Active Recall Q]",
    "recall_answer": " [Active Recall A]",
}


def _format_timestamp(sec: float | None) -> str:
    if sec is None:
        return "00:00"
    mins, secs = divmod(max(0, int(round(sec))), 60)
    return f"{mins:02d}:{secs:02d}"


def render_script_markdown(title: str, turns: list[ScriptTurn]) -> str:
    md_lines = [f"# {title}", ""]
    for turn in turns:
        ts = f"[{_format_timestamp(turn.start_sec)} - {_format_timestamp(turn.end_sec)}]"
        badge = _KIND_BADGES.get(turn.turn_kind, "")
        md_lines.extend(
            [f"### {ts} {turn.speaker_name}{badge} (`{turn.voice}`)", turn.raw_text, ""]
        )
    return "\n".join(md_lines)


def render_script_json(title: str, turns: list[ScriptTurn]) -> str:
    return json.dumps(
        {"title": title, "turns": [t.model_dump() for t in turns]}, ensure_ascii=False, indent=2
    )
