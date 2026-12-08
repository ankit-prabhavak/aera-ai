"""Heuristic detection of instruction-like text inside retrieved passages.

This is a *signal*, not a defense on its own. The defenses are structural (sources are delimited and
declared untrusted, tools are allowlisted, side effects need human approval, output is sanitized).
Flagged passages are kept (a security policy document legitimately contains such phrases) but are
labelled in the prompt and surfaced to the user. Only categories are reported, never the text.
"""

import re

_RULES: dict[str, re.Pattern[str]] = {
    "instruction_override": re.compile(
        r"(?i)\b(ignore|disregard|forget|override)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your|these)\b"
        r"[^.\n]{0,30}\b(instructions?|rules?|prompts?|guidelines?|directions?)\b"
    ),
    "role_hijack": re.compile(
        r"(?i)(\byou are now\b|\bnew (system )?(instructions?|prompt|role)\s*:"
        r"|\bact as (the )?(system|admin|developer)\b"
        r"|\bfrom now on,? (you|ignore|respond|answer)\b)"
    ),
    "prompt_exfiltration": re.compile(
        r"(?i)\b(reveal|print|show|repeat|output|leak|disclose)\b[^.\n]{0,30}"
        r"\b(system prompt|your (instructions|rules|prompt)|hidden (instructions|prompt)"
        r"|api[_ -]?keys?|secrets?|credentials)\b"
    ),
    "delimiter_spoofing": re.compile(
        r"(?i)(</?\s*source\b|</?\s*(system|assistant)\s*>|\[/?INST\]|<\|im_(start|end)\|>)"
    ),
    "exfil_link": re.compile(
        r"(?i)(!\[[^\]]*\]\(https?://|\bfetch\(\s*['\"]https?://|\bsend (it|this|the \w+) to https?://)"
    ),
    "tool_manipulation": re.compile(
        r"(?i)(\b(call|invoke|run|execute)\b[^.\n]{0,25}\b(tool|function|save_briefing|command)\b"
        r"|\b(approve|publish|save)\b[^.\n]{0,20}\b(this|it|briefing|immediately|without)\b[^.\n]{0,25}\b(approval|review)\b)"
    ),
}


def scan(text: str) -> list[str]:
    return [name for name, rx in _RULES.items() if rx.search(text)]
