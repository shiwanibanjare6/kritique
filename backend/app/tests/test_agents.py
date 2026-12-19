import asyncio

from app.agents.base import LLMReviewAgent, normalize_issue
from app.agents.merge_agent import merge_reviews, weighted_final_score
from app.agents.static_agent import StaticAgent, added_lines


PATCH = """@@ -10,3 +10,6 @@ def connect():
 import os
-old_line = 1
+API_KEY = "sk-live-1234567890abcdef"
+print("debug value", API_KEY)
 client = Client()
+# TODO: retry on failure
"""


def test_added_lines_track_new_file_line_numbers():
    lines = list(added_lines(PATCH))
    # line 10 is unchanged ("import os"), the removed line doesn't count,
    # so the first added line is line 11.
    assert lines[0] == (11, 'API_KEY = "sk-live-1234567890abcdef"')
    assert lines[1][0] == 12
    assert lines[2][0] == 14  # after the unchanged "client = Client()" at 13


def test_static_agent_finds_secret_debug_and_todo():
    result = asyncio.run(StaticAgent().review("config.py", PATCH))
    categories = {i["category"] for i in result["issues"]}
    assert categories == {"hardcoded_secret", "debug_statement", "todo_fixme"}
    secret = next(i for i in result["issues"] if i["category"] == "hardcoded_secret")
    assert secret["severity"] == "critical" and secret["line"] == 11


def test_static_agent_clean_diff_has_no_issues():
    clean = "@@ -1,1 +1,2 @@\n import os\n+TIMEOUT = int(os.environ['TIMEOUT'])\n"
    result = asyncio.run(StaticAgent().review("settings.py", clean))
    assert result["issues"] == []


def test_normalize_issue_coerces_bad_model_output():
    issue = normalize_issue({"line": "7", "severity": "BLOCKER", "category": "made_up", "comment": " x "})
    assert issue == {"line": 7, "severity": "info", "category": "other", "comment": "x"}
    assert normalize_issue({"comment": ""}) is None


def test_llm_agent_failure_returns_error_instead_of_raising():
    async def broken_llm(system, user):
        raise TimeoutError("rate limited")

    class Dummy(LLMReviewAgent):
        name = "security"

    result = asyncio.run(Dummy(llm=broken_llm).review("a.py", PATCH))
    assert result["score"] is None
    assert "rate limited" in result["error"]


def test_weighted_score_renormalises_when_an_agent_failed():
    assert weighted_final_score({"security": 80, "architecture": 80, "style": 80}) == 80
    # style failed: security (0.40) and architecture (0.35) are re-weighted
    assert weighted_final_score({"security": 100, "architecture": 25, "style": None}) == 65


def test_merge_caps_security_and_requires_changes_on_static_critical():
    results = {
        "static": {"issues": [{"line": 3, "severity": "critical", "category": "hardcoded_secret", "comment": "key"}]},
        "security": {"score": 95, "reason": "ok", "strengths": [], "issues": []},
        "style": {"score": 90, "reason": "ok", "strengths": [], "issues": []},
        "architecture": {"score": 90, "reason": "ok", "strengths": [], "issues": []},
    }
    review = merge_reviews("a.py", results)
    assert review["security_score"] == 40
    assert review["risk_level"] == "High"
    assert review["merge_recommendation"] == "Changes Required"


def test_merge_dedupes_same_issue_from_two_agents():
    dup = {"line": 5, "category": "debug_statement", "comment": "remove print"}
    results = {
        "static": {"issues": [dict(dup, severity="warning")]},
        "security": {"score": 90, "issues": []},
        "style": {"score": 80, "issues": [dict(dup, severity="info")]},
        "architecture": {"score": 90, "issues": []},
    }
    review = merge_reviews("a.py", results)
    assert len(review["issues"]) == 1
    assert review["issues"][0]["severity"] == "warning"


def test_static_agent_catches_prefixed_secret_names():
    patch = '@@ -1,0 +1,1 @@\n+STRIPE_API_KEY = "sk_live_51HxQe8Kd92LmZpQ7"\n'
    result = asyncio.run(StaticAgent().review("pay.py", patch))
    assert result["issues"][0]["category"] == "hardcoded_secret"
