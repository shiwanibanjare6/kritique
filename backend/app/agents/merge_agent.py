"""
Merge step: combines the four agents' results into one file review.

This step is deliberately NOT an LLM call. Scoring, risk level and the merge
recommendation follow fixed rules, so the same agent outputs always give the
same verdict, and the rules are easy to explain and tune.
"""

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}

# How much each dimension counts towards the final score.
WEIGHTS = {"security": 0.40, "architecture": 0.35, "style": 0.25}

# If the rule-based scan finds a critical issue (e.g. a leaked key), the
# security score is capped here no matter what the security LLM said.
STATIC_CRITICAL_SECURITY_CAP = 40


def _dedupe(issues: list[dict]) -> list[dict]:
    """Two agents often flag the same thing. Keep one per (line, category), highest severity wins."""
    best: dict[tuple, dict] = {}

    for issue in issues:
        key = (issue["line"], issue["category"])
        current = best.get(key)
        if current is None or SEVERITY_RANK[issue["severity"]] > SEVERITY_RANK[current["severity"]]:
            best[key] = issue

    return sorted(
        best.values(),
        key=lambda i: (-SEVERITY_RANK[i["severity"]], i["line"] or 0),
    )


def weighted_final_score(scores: dict[str, int | None]) -> int | None:
    """Weighted average over the agents that succeeded; weights are re-normalised if one failed."""
    available = {k: v for k, v in scores.items() if v is not None}
    if not available:
        return None

    total_weight = sum(WEIGHTS[k] for k in available)
    return round(sum(WEIGHTS[k] * v for k, v in available.items()) / total_weight)


def risk_level(issues: list[dict]) -> str:
    severities = {i["severity"] for i in issues}
    if "critical" in severities:
        return "High"
    if "warning" in severities:
        return "Medium"
    return "Low"


def merge_recommendation(final_score: int | None, issues: list[dict]) -> str:
    if any(i["severity"] == "critical" for i in issues):
        return "Changes Required"
    if final_score is not None and final_score < 70:
        return "Changes Required"
    if any(i["severity"] == "warning" for i in issues) or (final_score is not None and final_score < 85):
        return "Merge After Minor Changes"
    return "Ready to Merge"


def merge_reviews(filename: str, results: dict[str, dict]) -> dict:
    """
    `results` maps agent name -> AgentResult (static, security, style, architecture).

    Returns the per-file review shape the rest of the app already uses
    (summary, *_score, *_reason, risk_level, comments, ...).
    """
    static = results.get("static", {})
    llm_agents = {name: results.get(name, {}) for name in WEIGHTS}

    scores = {name: r.get("score") for name, r in llm_agents.items()}

    static_critical = any(i["severity"] == "critical" for i in static.get("issues", []))
    if static_critical and scores["security"] is not None:
        scores["security"] = min(scores["security"], STATIC_CRITICAL_SECURITY_CAP)

    final = weighted_final_score(scores)

    all_issues = _dedupe(
        [issue for r in results.values() for issue in r.get("issues", [])]
    )

    reasons = {}
    for name, r in llm_agents.items():
        if r.get("error"):
            reasons[name] = f"{name.title()} agent unavailable ({r['error']})."
        else:
            reasons[name] = r.get("reason", "")

    summary_lines = [
        f"{name.title()} ({scores[name] if scores[name] is not None else 'n/a'}/100): {reasons[name]}"
        for name in WEIGHTS
    ]
    if static.get("issues"):
        summary_lines.append(f"Static scan: {static.get('reason', '')}")

    strengths = []
    for r in llm_agents.values():
        for s in r.get("strengths", []):
            if s not in strengths:
                strengths.append(s)

    weaknesses = [
        f"[{i['severity']}] {i['comment']}"
        for i in all_issues
        if i["severity"] in ("critical", "warning")
    ]

    return {
        "summary": "\n".join(summary_lines),
        "security_score": scores["security"],
        "security_reason": reasons["security"],
        "style_score": scores["style"],
        "style_reason": reasons["style"],
        "architecture_score": scores["architecture"],
        "architecture_reason": reasons["architecture"],
        "final_score": final,
        "risk_level": risk_level(all_issues),
        "merge_recommendation": merge_recommendation(final, all_issues),
        "strengths": strengths[:5],
        "weaknesses": weaknesses[:5],
        # Only issues with a line number can become inline GitHub comments.
        "comments": [
            {"line": i["line"], "severity": i["severity"], "comment": i["comment"], "category": i["category"]}
            for i in all_issues
            if i["line"] is not None
        ],
        "issues": all_issues,
        "agents": results,
    }
