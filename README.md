# ⟳ The Reproducer

> **Autonomous Issue Triage · Bug Reproduction · Self-Healing Agent**

Paste a GitHub issue (or point a webhook at your repo) and The Reproducer will:

1. Parse the issue with an LLM
2. Fetch the real source files from your GitHub repo
3. Execute the bug in an ephemeral Docker sandbox
4. Locate the exact crash site (file · line · function)
5. Generate a minimal patch
6. Write a failing → passing test
7. Push the fix to a branch and open a Pull Request

---

## 🏗️ Architecture

```
Issue Text / GitHub Webhook
         │
         ▼
┌─────────────────┐
│  Safety Proxy   │  Blocks prompt injection & dangerous commands
└────────┬────────┘
         ▼
┌─────────────────┐
│  Investigator   │  LLM parses issue → structured JSON (language, steps, deps)
└────────┬────────┘
         ▼
┌─────────────────┐
│  GitHub Fetch   │  Pulls real source files from your repo for context
└────────┬────────┘
         ▼
┌─────────────────┐
│  Sandbox Pilot  │  Ephemeral Docker (256 MB · no network · read-only)
└────────┬────────┘   Falls back to local execution on Windows
         ▼
┌─────────────────┐
│ Crash Analyzer  │  Stack trace → file : line : function
└────────┬────────┘
         ▼
┌─────────────────┐
│  Verdict Guard  │  Reproduced? · Severity · Confidence %
└────────┬────────┘
         ▼
┌─────────────────┐
│ Patch Architect │  Minimal fix + git diff
└────────┬────────┘   SyntaxErrors fixed deterministically via ast.parse
         ▼
┌─────────────────┐
│ Test Generator  │  FAIL before fix → PASS after fix
└────────┬────────┘
         ▼
┌─────────────────┐
│  GitHub Agent   │  Push branch · Open PR · Post issue comment
└─────────────────┘
```

---

## 🚀 Quick Start

### Prerequisites

| Tool | Version |
|------|---------|
| Python | 3.11+ |
| Node.js | 20+ |
| Docker | any recent version (optional — falls back to local) |
| Ollama | latest (`mistral` model) |

### 1. Clone & configure

```bash
git clone https://github.com/HEAVENLYBEING112/triage
cd the-reproducer
cp .env.example .env
# Edit .env — add your GITHUB_TOKEN
```

### 2. Pull the LLM

```bash
ollama pull mistral
ollama serve          # keep this running in a separate terminal
```

### 3. Backend

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### 4. Frontend

```bash
cd frontend
npm install
npm run dev
# Opens at http://localhost:3000
```

### 5. (Optional) Docker Compose

```bash
# Build the sandbox base image first
docker build -t reproducer-sandbox:latest docker/sandbox/

# Start everything
GITHUB_TOKEN=your-token docker compose up
```

---

## 🎬 Demo Run

```bash
cd demo
python demo_run.py
```

Expected output:

```
══════════════════════════════════════════════════════════════
  THE REPRODUCER — Demo Run
══════════════════════════════════════════════════════════════

  ▶ [SAFETY_PROXY]    Scanning issue text for injection patterns…
  ✓ [SAFETY_PROXY]    Safety check passed.
  ▶ [INVESTIGATOR]    Calling LLM to parse issue structure…
  ✓ [INVESTIGATOR]    Detected python issue. 3 steps extracted.
  ▶ [GITHUB]          Fetching relevant files from repo…
  ✓ [GITHUB]          Fetched 1 file(s): sample.py
  ▶ [SANDBOX_PILOT]   Spinning up ephemeral Docker container…
  ✓ [SANDBOX_PILOT]   Exit code 1 — crash confirmed in sandbox ✓
  ▶ [CRASH_ANALYZER]  Parsing stack trace…
  ✓ [CRASH_ANALYZER]  Fault: sample.py:14 in divide()
  ✓ [VERDICT_GUARD]   REPRODUCED ✓ — Severity: HIGH — Confidence: 94%
  ✓ [PATCH_ARCHITECT] Patch ready — 2 lines changed.
  ✓ [TEST_GENERATOR]  test_divide_zero_raises_error: FAIL→PASS ✓
  ✓ [GITHUB]          Fix pushed & PR opened: https://github.com/…/pull/1
  ✓ [ORCHESTRATOR]    Pipeline complete — evidence bundle ready.

══════════════════════════════════════════════════════════════
  STATUS: COMPLETE
══════════════════════════════════════════════════════════════
```

---

## 🌐 API Reference

### Submit an issue

```bash
curl -X POST http://localhost:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d @demo/sample_issue.json
# → {"job_id": "abc-123", "status": "accepted"}
```

### Poll status

```bash
curl http://localhost:8000/api/status/abc-123
```

### Stream live logs (SSE)

```bash
curl http://localhost:8000/api/stream/abc-123
```

### Download evidence bundle

```bash
curl http://localhost:8000/api/download/abc-123/bundle > evidence.json
```

### List recent jobs

```bash
curl http://localhost:8000/api/jobs?limit=5
```

### GitHub Webhook

Point your repo's webhook to:

```
POST http://your-server:8000/api/webhook/github
```

Events: `issues` (opened + labeled `bug`)

---

## ⚙️ Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `GITHUB_TOKEN` | ✅ | Personal access token — needs `repo` scope to push branches and open PRs |
| `GITHUB_REPO` | ✅ | Target repo in `owner/repo` format (default: `HEAVENLYBEING112/triage`) |
| `GITHUB_WEBHOOK_SECRET` | Optional | Validates webhook payloads from GitHub |

Ollama runs locally at `http://localhost:11434` — no API key required.

---

## 🔒 Security

- Docker containers run with `--network disabled`, `--memory 256m`, `--read-only`, `user=nobody`
- Safety proxy blocks: prompt injection, `rm -rf`, curl-to-bash, fork bombs, and other dangerous patterns
- GitHub webhook payloads are verified via HMAC signature when `GITHUB_WEBHOOK_SECRET` is set
- `GITHUB_TOKEN` is read from `.env` — never hardcoded in source

---

## 📁 Project Structure

```
the-reproducer/
├── backend/
│   ├── main.py              # FastAPI app — endpoints & SSE streaming
│   ├── models.py            # Pydantic models for all pipeline stages
│   ├── orchestrator.py      # 9-step pipeline coordinator
│   ├── prompts.py           # All LLM prompt templates
│   ├── webhook.py           # GitHub webhook handler
│   ├── requirements.txt
│   └── agents/
│       ├── safety.py        # Anti-injection proxy
│       ├── investigator.py  # Issue parser — LLM + ast.parse pre-check
│       ├── sandbox.py       # Docker executor with Windows local fallback
│       ├── analyzer.py      # Crash analyzer — LLM + regex fallback
│       ├── verdict.py       # Verdict evaluator (LLM)
│       ├── patch.py         # Fix generator — deterministic for SyntaxError, LLM otherwise
│       ├── test_gen.py      # Test writer (LLM)
│       └── github_agent.py  # Repo fetch · push_fix · create_pull_request · post comment
├── frontend/
│   ├── src/
│   │   ├── App.jsx          # Full dashboard UI with Sandbox + GitHub tabs
│   │   └── main.jsx
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── docker/
│   └── sandbox/
│       └── Dockerfile       # Sandbox base image
├── demo/
│   ├── demo_run.py          # CLI demo
│   └── sample_issue.json    # Sample input
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 🧠 Extending The Reproducer

### Add a new language

1. Add the Docker image to `LANGUAGE_IMAGES` in `agents/sandbox.py`
2. Add the test framework mapping in `agents/test_gen.py`
3. Add the dependency installer block in `_build_script()`

### Add a new agent

1. Create `backend/agents/my_agent.py`
2. Add the step to `orchestrator.py`
3. Add prompt templates to `prompts.py`
4. Add the output model to `models.py`

### Change the LLM

The default model is `mistral` via Ollama. To switch:

1. `ollama pull <model-name>`
2. Update the model name in each agent's `_call_llm()` method
