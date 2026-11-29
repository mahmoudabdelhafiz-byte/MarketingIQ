"""Write docs/agency-playbooks/product-specs.md from the playbook JSON files.

The JSON files are the source of truth (the app scores and plans from them); this script only
renders them for people. Run it after changing a playbook:

    python scripts/playbook_spec.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAYBOOKS = ROOT / "src" / "marketingiq" / "playbooks"
OUT = ROOT / "docs" / "agency-playbooks" / "product-specs.md"
ORDER = [
    "cardiq",
    "techselectai",
    "unifyri",
    "attendanceiq",
    "manpoweriq",
    "cctviq",
    "yardsyncs",
    "portsyncs",
    "terminal-intelligence",
]
CHANNELS = {
    "EMAIL": "Email (first touch, via Campaigns approval)",
    "EMAIL_FOLLOW_UP": "Email follow-up",
    "EMAIL_BREAKUP": "Email, last note",
    "LINKEDIN_CONNECT": "LinkedIn connection note",
    "LINKEDIN_MESSAGE": "LinkedIn message",
    "WHATSAPP": "WhatsApp (opt-in only)",
    "CALL": "Call (talking points)",
}
ROLES = {
    "economic_buyer": "Economic buyer",
    "champion": "Champion",
    "evaluator": "Evaluator",
    "user": "User",
}


def cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render(key: str, data: dict, library: dict) -> list[str]:
    icp, scoring = data["icp"], data["scoring"]
    size_min = scoring["firmographic"].get("size_min")
    size_max = scoring["firmographic"].get("size_max")
    status = "" if data["status"] == "active" else f" — status: **{data['status']}**"
    lines = [f"## {data['product_names'][0]} (`{key}.v{data['version']}`){status}", ""]
    lines += [data["summary"], ""]
    if data["status"] != "active":
        lines += [
            "> Scope to confirm: sequences stay blocked until the product's value proposition is "
            "filled in MarketingIQ, and drafts use only that text (no segment angles).",
            "",
        ]
    lines += ["### Ideal customer profile", ""]
    lines += [
        f"- Countries: {', '.join(icp['countries'])}",
        f"- Company size: {size_min or 'any'}–{size_max or 'any'} employees",
        "",
        "| Segment | Matched on (EN/AR keywords) | Angle used in drafts |",
        "|---|---|---|",
    ]
    for segment in icp["segments"]:
        keywords = ", ".join(dict.fromkeys(segment["keywords"]))
        lines.append(f"| {cell(segment['label'])} | {cell(keywords)} | {cell(segment['angle'])} |")
    lines += ["", "Buying committee (matched on job title, English or Arabic):", ""]
    for group in icp["committee"]:
        titles = ", ".join(group["titles"])
        lines.append(f"- **{ROLES.get(group['role'], group['role'])}**: {titles}")
    lines += ["", "### Buying signals detected", ""]
    lines += ["| Tier | Signal | Found on |", "|---|---|---|"]
    for item in sorted(data["signals"], key=lambda s: s["tier"]):
        signal = library[item["id"]]
        hints = ", ".join(signal.get("page_hints", [])[:6]) or "home, careers, news, about"
        lines.append(f"| {item['tier']} | {cell(signal['label'])} | {cell(hints)} |")
    lines += [
        "",
        "Every signal is stored with the page URL and the quoted sentence. A quote that only "
        "mentions years before last year is marked stale and scores 0.",
        "",
        "### Lead score (0–100)",
        "",
        "| Part | Criterion | Points |",
        "|---|---|---|",
    ]
    f, s, k, e = (scoring[p] for p in ("firmographic", "signals", "stakeholders", "engagement"))
    rows = [
        ("Firmographic fit", "Industry/description matches an ICP segment", f["segment_match"]),
        ("", "Country in target list (record, researched fact or ccTLD)", f["country_match"]),
        ("", f"Size {size_min or 0}–{size_max or 'any'} (half if range overlaps)", f["size_match"]),
        ("", "**Part cap**", f["max"]),
        (
            "Buying signals",
            "Each fresh signal: tier 1 / 2 / 3",
            f"{s['tier_points']['1']} / {s['tier_points']['2']} / {s['tier_points']['3']}",
        ),
        ("", "**Part cap**", s["max"]),
        ("Stakeholders", "Economic buyer identified", k["economic_buyer"]),
        ("", "Champion or evaluator identified", k["champion_or_evaluator"]),
        ("", "A verified, sendable email for a stakeholder", k["sendable_email"]),
        ("", "**Part cap**", k["max"]),
        (
            "Engagement",
            "Replied / positive reply / meeting booked",
            f"{e['replied']} / {e['positive_reply']} / {e['meeting']}",
        ),
        ("", "**Part cap**", e["max"]),
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    lines += ["", "Unknown data scores 0 and is listed as a gap; it is never assumed.", ""]
    lines += ["| Tier | Score | Action |", "|---|---|---|"]
    for band in scoring["bands"]:
        lines.append(f"| {band['tier']} | ≥ {band['min']} | {cell(band['action'])} |")
    lines += ["", "Disqualifiers (score set to 0, tier D):", ""]
    lines += [f"- {d}" for d in scoring.get("disqualifiers", [])]
    lines += ["", "### Outreach sequence (drafts for approval; nothing is sent automatically)", ""]
    lines += ["| Step | Day | Channel | Purpose |", "|---|---|---|---|"]
    for number, step in enumerate(data["sequence"], start=1):
        channel = CHANNELS.get(step["channel"], step["channel"])
        lines.append(f"| {number} | {step['day']} | {channel} | {cell(step['purpose'])} |")
    lines += [
        "",
        "In Saudi Arabia and Egypt (consent countries) the plan opens with a LinkedIn connection "
        "and a LinkedIn message asking permission; email and call steps stay blocked until "
        "consent is recorded. Days move to the next working day (local weekend, Eid, national "
        "days, last ten days of Ramadan).",
        "",
    ]
    offer = data.get("offer") or {}
    if offer:
        lines += ["### Offer", ""]
        lines += [f"- {k.replace('_', ' ').capitalize()}: {v}" for k, v in offer.items()]
        lines.append("")
    if data.get("discovery_questions"):
        lines += ["### Discovery questions", ""]
        lines += [f"{i}. {q}" for i, q in enumerate(data["discovery_questions"], start=1)]
        lines.append("")
    if data.get("ai_visibility_prompts"):
        lines += ["### AI-visibility prompts to check monthly", ""]
        lines += [f"- {q}" for q in data["ai_visibility_prompts"]]
        lines.append("")
    return lines


def main() -> int:
    library = json.loads((PLAYBOOKS / "signals.v1.json").read_text(encoding="utf-8"))["signals"]
    lines = [
        "# Product playbooks: ICP, buying signals, lead score and sequence",
        "",
        "Generated by `scripts/playbook_spec.py` from `src/marketingiq/playbooks/*.json` "
        "(the files the app uses). Do not edit by hand.",
        "",
        "Methods adapted from the agency-agents persona library (MIT); see "
        "`src/marketingiq/prompts/THIRD_PARTY_NOTICES.md`.",
        "",
    ]
    for key in ORDER:
        path = PLAYBOOKS / f"{key}.v1.json"
        lines += render(key, json.loads(path.read_text(encoding="utf-8")), library)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines).rstrip() + "\n"
    if "--check" in sys.argv:
        return 0 if OUT.exists() and OUT.read_text(encoding="utf-8") == text else 1
    OUT.write_text(text, encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
