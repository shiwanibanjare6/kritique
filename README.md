# Kritique.ai

> AI-powered GitHub Pull Request Review Platform

Kritique.ai is a full-stack platform that connects with GitHub repositories and automatically analyzes pull requests across **Security, Style, and Architecture**. It provides structured code-review results through a centralized dashboard with scores, risk assessment, file-level comments, strengths, weaknesses, and review analytics.

---

## 🚀 Live Demo

**Frontend:**  
https://kritique-three.vercel.app

**Backend API:**  
https://kritique-6zrw.onrender.com

**GitHub Repository:**  
https://github.com/shiwanibanjare6/kritique

---

## ✨ Features

### 🔐 GitHub Authentication

- Sign in using your GitHub account.
- Secure authentication using Auth.js / NextAuth.
- GitHub account information is used to access repositories and pull requests.
- Protected application routes ensure that dashboard data is accessible only to authenticated users.

---

### 📂 GitHub Repository Integration

Users can connect their GitHub repositories to Kritique.ai.

Functionality includes:

- View GitHub repositories.
- Connect repositories to Kritique.
- View repository details.
- Associate repositories with pull requests.
- Retrieve repository information through the GitHub API.

---

### 🔄 Pull Request Integration

Kritique.ai integrates directly with GitHub Pull Requests.

The platform can:

- Retrieve pull requests.
- Display pull request information.
- Associate pull requests with repositories.
- Retrieve changed files and pull-request information.
- Process pull requests for review.
- Store review results for later access.

---

### 🔔 GitHub Webhooks

GitHub Webhooks allow Kritique.ai to receive events from connected repositories.

The webhook-based architecture allows the application to react when relevant GitHub activity occurs instead of requiring the user to manually submit every pull request.

The general flow is:

```text
GitHub Repository
       │
       ▼
 GitHub Webhook
       │
       ▼
   FastAPI
       │
       ▼
Pull Request Processing
       │
       ▼
   Code Review
       │
       ▼
 PostgreSQL
```

---

### 🤖 Multi-Agent Review (LangGraph)

Each changed file is reviewed by a **LangGraph** graph of four agents that run **in parallel**, followed by a merge step:

```text
            ┌──> static (rule-based) ──┐
            ├──> security  (LLM) ──────┤
    START ──┤                          ├──> merge ──> END
            ├──> style     (LLM) ──────┤
            └──> architecture (LLM) ───┘
```

| Agent | Type | Looks for |
|---|---|---|
| `static` | Regex rules, no LLM | Hardcoded secrets (API keys, AWS/GitHub tokens, private keys), debug statements, TODO/FIXME, with exact new-file line numbers |
| `security` | LLM | Secrets, SQL/command injection, unsafe config, missing input validation |
| `style` | LLM | Naming, leftover debug/test code, dead or duplicated code |
| `architecture` | LLM | Error handling, coupling, separation of concerns, performance (e.g. N+1 queries) |
| `merge` | Deterministic rules | Weighted score (security 40%, architecture 35%, style 25%), duplicate-issue removal, risk level and merge recommendation |

Design choices:

- **Fixed issue taxonomy.** Every agent tags issues with one of 13 categories (`hardcoded_secret`, `injection`, `debug_statement`, ...). This keeps output consistent and makes automatic evaluation possible.
- **Rule-based guardrail.** If the static agent finds a critical issue (e.g. a leaked key), the security score is capped at 40 and the PR is marked *Changes Required*, whatever the LLM said.
- **Graceful failure.** If one LLM agent fails (rate limit, invalid JSON), the others still run and the final score is re-weighted over the agents that succeeded.
- **Pluggable model.** Agents call any OpenAI-compatible endpoint (Groq by default, `LLM_MODEL` / `LLM_BASE_URL` in `.env`), and tests inject a fake model, so no API key is needed for CI.

After all files are reviewed, one more LLM call turns the per-file reviews into a PR-level summary, which is posted back to GitHub as a review with inline comments.

Code: `backend/app/graph/` (graph, state, nodes) and `backend/app/agents/` (agents and merge rules).

---

### 📊 Evaluation

`backend/eval/` contains a small benchmark of **20 diffs**: 15 with issues planted on purpose (16 issues across 11 categories) and 5 clean diffs that should not be flagged.

```bash
cd backend
python -m eval.run_eval --static-only   # rule-based baseline, no API key needed
python -m eval.run_eval                 # full multi-agent review (needs GROQ_API_KEY in .env)
```

It reports detection rate, per-category recall, false-positive rate on the clean diffs, and median latency per file, and writes the full results to `eval/results_<mode>.json`.

| Mode | Issues found | Detection rate | False positives (clean diffs) |
|---|---|---|---|
| Static rules only (baseline) | 7 / 16 | 43.8% | 0 / 5 |
| Multi-agent (LangGraph + LLM) | run `python -m eval.run_eval` | | |

---

### 🧪 Tests

```bash
cd backend
pytest app/tests
```

The agent and graph tests use a fake LLM, so they run in CI without an API key. They check line-number tracking in diffs, secret and debug detection, score re-weighting when an agent fails, duplicate removal, and that the LLM agents really run in parallel.
