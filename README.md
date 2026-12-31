# ⟳ The Reproducer

> **Autonomous Multi-Language Issue Triage · Bug Reproduction · Verified Self-Healing Agent**

Paste a GitHub issue, raw code snippet, or connect a GitHub webhook, and **The Reproducer** will:

1. **Screen** issue text for prompt injection and unsafe shell commands
2. **Parse & route** the reproduction steps across **11 languages** (Python, JS/TS, Java, C++, Rust, Go, Dart, Swift, Ruby, PHP)
3. **Fetch** matching source files from your GitHub repository
4. **Reproduce** the crash inside an ephemeral Docker container (or isolated local temp sandbox)
5. **Pinpoint** the fault deterministically (`file · line · function`) from compiler & runtime traces
6. **Generate & verify** a minimal patch (re-running the sandbox to confirm exit code `0`)
7. **Synthesize** a regression test and optionally open a Pull Request + issue comment

---

## ⚡ Key Engineering Highlights

- **Deterministic-First Pipeline (Low Latency & Low Token Cost):**
  - `Investigator`, `CrashAnalyzer`, `VerdictGuard`, and Python `SyntaxError` repairs resolve deterministically before calling an LLM.
  - `PatchArchitect` targets only the matched crash file and uses compact `±50`-line window `SEARCH/REPLACE` edits for files over 120 lines.
- **Modular Language Registry (`backend/agents/languages/`):** Every language is a self-contained `LanguagePlugin` defining its runtime image, compile/run command, deterministic trace parser, raw-code detector, and test framework.
- **Pluggable LLM Backend (`backend/llm_client.py`):** Switch cleanly between local **Ollama** (`qwen2.5-coder:7b`, `mistral`), **OpenAI-compatible** APIs (OpenAI, Groq, OpenRouter, DeepSeek, local MLX/vLLM), or **Google Gemini** via `.env`.
- **Verified Self-Healing:** Re-runs generated standalone patches in the sandbox (`Patch verified in sandbox ✓ (exit 0)`) and logs LLM call/character telemetry per run.

---

## 🏗️ Architecture

```
Issue Text / Code Snippet / GitHub Webhook
         │
         ▼
┌──────────────────────┐
│    Safety Proxy      │  Blocks prompt injection & dangerous shell patterns
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│    Investigator      │  Raw-code / fenced-block fast-path → LLM fallback
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│    GitHub Fetch      │  Fetches matching multi-language source files
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│    Sandbox Pilot     │  Ephemeral Docker (256 MB, --network none) or isolated local tmpdir
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│   Crash Analyzer     │  Deterministic multi-language trace/compiler parser → LLM fallback
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│    Verdict Guard     │  Deterministic exit/signature triage → LLM fallback
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│   Patch Architect    │  AST syntax fix or crash-file SEARCH/REPLACE patch + unified diff
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│  Sandbox Re-Verify   │  Re-executes patch to confirm exit code 0
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│   Test Generator     │  Failing → Passing test in language's native framework
└────────┬─────────────┘
         ▼
┌──────────────────────┐
│    GitHub Agent      │  Pushes branch · Opens Pull Request · Posts issue summary
└──────────────────────┘
```

---

## 🧩 Supported Languages

| Language | Aliases | Sandbox Image | Test Framework | Deterministic Trace & Compiler Parser |
|----------|---------|---------------|----------------|--------------------------------------|
| **Python** | `py`, `python3` | `python:3.11-slim` | `pytest` | Tracebacks + `ast.parse` syntax fixer |
| **JavaScript** | `js`, `node` | `node:20-slim` | `jest` | V8 stack frames |
| **TypeScript** | `ts` | `node:20-slim` | `jest` | `tsc` diagnostics + V8 stack frames |
| **Java** | — | `eclipse-temurin:21-alpine` | `junit` | `javac` errors + JVM stack frames |
| **C++** | `c++`, `cxx`, `cc` | `gcc:14-bookworm` | `googletest` | `g++`/`clang++`, ASan/UBSan & uncaught exceptions |
| **Rust** | `rs` | `rust:1.77-slim` | `cargo test` | `rustc` diagnostics + `panicked at` frames |
| **Go** | `golang` | `golang:1.22-alpine` | `go test` | Go compiler errors + `panic:` stack frames |
| **Dart** | `flutter` | `dart:stable` | `dart test` | Dart CFE errors + VM stack frames |
| **Swift** | — | `swift:5.10-slim` | `xctest` | `swiftc` errors + `Fatal error:` traces |
| **Ruby** | `rb` | `ruby:3.3-slim` | `rspec` | Ruby stack frames |
| **PHP** | — | `php:8.3-cli` | `phpunit` | PHP error & line traces |

> Companion multi-language benchmark suite (108 cases across 9 languages): [`HEAVENLYBEING112/triage`](https://github.com/HEAVENLYBEING112/triage)

---

## 🚀 Quick Start

### Prerequisites

- **Python** 3.11+
- **Node.js** 20+
- **Docker** (optional — automatically falls back to isolated local temp execution)
- **LLM** (optional for deterministic cases — Ollama locally or any OpenAI-compatible / Gemini key)

### 1. Clone & configure

```bash
git clone https://github.com/HEAVENLYBEING112/Reproducer
cd Reproducer
cp .env.example .env
# Edit .env to configure GITHUB_TOKEN and LLM_PROVIDER / LLM_MODEL
```

### 2. Configure an LLM (Optional)

**Local via Ollama:**

```bash
ollama pull qwen2.5-coder:7b   # or mistral
ollama serve
```

**Cloud / OpenAI-compatible / Gemini:** set `LLM_PROVIDER` (`openai_compatible` or `gemini`), `LLM_MODEL`, `LLM_BASE_URL`, and `LLM_API_KEY` in `.env`.

### 3. Start the Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn backend.main:app --reload --port 8000
```

### 4. Start the Frontend

```bash
cd frontend
npm install
npm run dev
# Opens at http://localhost:3000 (or Vite's assigned port)
```

### 5. Run the Test Suite

```bash
pytest -v backend/tests
```

---

## 🌐 API Reference

| Method & Path | Description |
|---|---|
| `POST /api/analyze` | Submit `issue_text`, optional `repo_url`, `issue_number`, `language_hint` |
| `GET /api/status/{job_id}` | Poll full `PipelineResult` for a job |
| `GET /api/stream/{job_id}` | Stream live agent logs via Server-Sent Events (`text/event-stream`) |
| `GET /api/download/{job_id}/bundle` | Download complete JSON evidence bundle |
| `GET /api/jobs?limit=10` | List recent pipeline jobs |
| `POST /api/webhook/github` | GitHub `issues` webhook receiver (with HMAC verification) |

---

## ⚙️ Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `GITHUB_TOKEN` | `""` | Personal access token (`repo` scope) for fetching source files, pushing branches, and opening PRs |
| `GITHUB_REPO` | `HEAVENLYBEING112/triage` | Default target repository (`owner/repo`) |
| `GITHUB_WEBHOOK_SECRET` | `""` | Optional HMAC secret for validating GitHub webhooks |
| `LLM_PROVIDER` | `ollama` | `ollama`, `openai_compatible`, or `gemini` |
| `LLM_MODEL` | `mistral` | Model name (e.g. `qwen2.5-coder:7b`, `gpt-4o-mini`, `gemini-2.5-flash`) |
| `LLM_BASE_URL` | `http://localhost:11434` | Endpoint URL for Ollama or OpenAI-compatible servers |
| `LLM_API_KEY` | `""` | API key for cloud LLM providers |

---

## 📁 Project Structure

```
Reproducer/
├── backend/
│   ├── main.py                      # FastAPI endpoints & SSE streaming
│   ├── models.py                    # Pydantic schemas for pipeline stages
│   ├── llm_client.py                # Pluggable Ollama / OpenAI-compatible / Gemini client
│   ├── orchestrator.py              # End-to-end pipeline + post-patch sandbox verification
│   ├── prompts.py                   # Compact multi-language & SEARCH/REPLACE prompts
│   ├── webhook.py                   # GitHub webhook verification & handler
│   ├── requirements.txt
│   ├── agents/
│   │   ├── languages/               # Modular LanguagePlugin registry & parsers
│   │   │   ├── base.py
│   │   │   ├── builtins.py
│   │   │   └── __init__.py
│   │   ├── safety.py                # Prompt-injection & command filter
│   │   ├── investigator.py          # Issue parser (deterministic fast-paths + LLM)
│   │   ├── sandbox.py               # Docker / isolated local execution
│   │   ├── analyzer.py              # Multi-language stack/compiler trace analyzer
│   │   ├── verdict.py               # Deterministic + LLM verdict evaluator
│   │   ├── patch.py                 # Crash-file patcher + SEARCH/REPLACE diffing
│   │   ├── test_gen.py              # Native framework test generator
│   │   └── github_agent.py          # Multi-language repo fetch, push & PR automation
│   └── tests/                       # Unit & live sandbox E2E test suite
├── frontend/
│   ├── src/
│   │   ├── App.jsx                  # Dashboard with repo/language controls & live tabs
│   │   ├── components/UiPrimitives.jsx
│   │   └── constants/reproducer.js
│   ├── package.json
│   └── vite.config.js
├── docker/
│   └── sandbox/Dockerfile
├── demo/
│   ├── demo_run.py
│   └── sample_issue.json
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## 🧠 Extending The Reproducer

- **Add a new language:** Add a `LanguagePlugin` entry in `backend/agents/languages/builtins.py` specifying its `docker_image`, `extensions`, `step_builder_fn`, `crash_parser_fn`, and `test_framework`.
- **Switch models/providers:** Set `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, and `LLM_API_KEY` in `.env`.
