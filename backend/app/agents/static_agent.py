"""
Rule-based (non-LLM) agent.

It scans only the ADDED lines of the diff with regular expressions. It is
fast, free and deterministic, so it acts as a guardrail: a leaked API key is
flagged even if the LLM agents miss it or the LLM call fails.
"""

import re

from app.agents.base import empty_result


HUNK_HEADER = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# (category, severity, compiled pattern, message)
RULES = [
    (
        "hardcoded_secret",
        "critical",
        re.compile(
            r"""(?i)\b\w*(api[_-]?key|secret|password|passwd|token|access[_-]?key)\w*\s*[:=]\s*["'][^"'\s]{8,}["']"""
        ),
        "Possible hardcoded secret. Load it from an environment variable or a secret manager.",
    ),
    (
        "hardcoded_secret",
        "critical",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "Looks like an AWS access key ID committed to the code.",
    ),
    (
        "hardcoded_secret",
        "critical",
        re.compile(r"\b(ghp|gho|github_pat)_[A-Za-z0-9_]{20,}\b"),
        "Looks like a GitHub token committed to the code.",
    ),
    (
        "hardcoded_secret",
        "critical",
        re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "A private key is committed to the repository.",
    ),
    (
        "debug_statement",
        "warning",
        re.compile(r"^\s*(print\(|console\.(log|debug)\(|debugger;?|breakpoint\(\)|import pdb|pdb\.set_trace\(\))"),
        "Debug statement left in the code. Remove it or use the project logger.",
    ),
    (
        "todo_fixme",
        "info",
        re.compile(r"(#|//|/\*)\s*(TODO|FIXME|HACK|XXX)\b"),
        "Unresolved TODO/FIXME comment.",
    ),
]


def added_lines(patch: str):
    """
    Yield (new_file_line_number, text) for every added line in a unified diff.

    The hunk header "@@ -10,4 +12,6 @@" says the new-file side starts at
    line 12. Added ("+") and unchanged (" ") lines move the counter forward;
    removed ("-") lines do not exist in the new file, so they do not.
    """
    new_line = None

    for raw in patch.splitlines():
        header = HUNK_HEADER.match(raw)
        if header:
            new_line = int(header.group(1))
            continue

        if new_line is None or raw.startswith("+++") or raw.startswith("---"):
            continue

        if raw.startswith("+"):
            yield new_line, raw[1:]
            new_line += 1
        elif raw.startswith("-"):
            continue
        else:
            new_line += 1


class StaticAgent:
    name = "static"

    async def review(self, filename: str, patch: str) -> dict:
        result = empty_result(self.name)
        issues = []

        for line_no, text in added_lines(patch or ""):
            for category, severity, pattern, message in RULES:
                if pattern.search(text):
                    issues.append(
                        {
                            "line": line_no,
                            "severity": severity,
                            "category": category,
                            "comment": message,
                        }
                    )
                    break  # one finding per line is enough

        result["issues"] = issues
        result["reason"] = (
            f"Rule-based scan found {len(issues)} issue(s) in added lines."
            if issues
            else "Rule-based scan found no secrets, debug statements or TODOs."
        )
        # The static agent flags issues but does not produce a quality score.
        return result
