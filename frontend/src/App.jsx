import { useState, useEffect, useRef, useCallback } from "react";

// ── Demo data (simulates a full pipeline run) ─────────────────────────────────
const DEMO_ISSUE = `**Title:** \`divide()\` returns \`None\` instead of raising \`ZeroDivisionError\`

**Environment:** Python 3.11 · mathutils 1.2.3

**Description:**
When calling \`divide(10, 0)\`, the function silently returns \`None\` causing
confusing downstream \`TypeError\` instead of the expected \`ZeroDivisionError\`.

**Steps to reproduce:**
\`\`\`python
from mathutils import divide
result = divide(10, 0)
print(result + 5)   # TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
\`\`\`

**Stack trace:**
\`\`\`
File "test_divide.py", line 4, in <module>
    print(result + 5)
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
\`\`\``;

const DEMO_LOGS = [
  { id:1,  ts:"00:00.1", agent:"safety_proxy",   level:"info",    msg:"Scanning issue text for injection patterns…" },
  { id:2,  ts:"00:00.3", agent:"safety_proxy",   level:"success", msg:"Safety check passed — 0 threats detected." },
  { id:3,  ts:"00:00.4", agent:"investigator",   level:"info",    msg:"Calling LLM to parse issue structure…" },
  { id:4,  ts:"00:01.2", agent:"investigator",   level:"info",    msg:"Language detected: Python 3.11" },
  { id:5,  ts:"00:01.4", agent:"investigator",   level:"success", msg:"3 reproduction steps extracted. 1 error signature found." },
  { id:6,  ts:"00:01.5", agent:"sandbox_pilot",  level:"info",    msg:"Pulling image python:3.11-slim…" },
  { id:7,  ts:"00:02.1", agent:"sandbox_pilot",  level:"info",    msg:"Container started — memory: 256MB, network: disabled" },
  { id:8,  ts:"00:02.3", agent:"sandbox_pilot",  level:"info",    msg:"Installing dependencies: mathutils==1.2.3" },
  { id:9,  ts:"00:03.0", agent:"sandbox_pilot",  level:"info",    msg:"Executing reproduction step 1/3…" },
  { id:10, ts:"00:03.4", agent:"sandbox_pilot",  level:"info",    msg:"Executing reproduction step 2/3…" },
  { id:11, ts:"00:03.8", agent:"sandbox_pilot",  level:"info",    msg:"Executing reproduction step 3/3…" },
  { id:12, ts:"00:04.1", agent:"sandbox_pilot",  level:"success", msg:"Exit code 1 — crash confirmed in sandbox ✓" },
  { id:13, ts:"00:04.2", agent:"crash_analyzer", level:"info",    msg:"Parsing stack trace with LLM…" },
  { id:14, ts:"00:05.0", agent:"crash_analyzer", level:"success", msg:"Fault: mathutils/core.py:14 in divide() — TypeError" },
  { id:15, ts:"00:05.1", agent:"verdict_guard",  level:"info",    msg:"Evaluating reproduction confidence…" },
  { id:16, ts:"00:05.8", agent:"verdict_guard",  level:"success", msg:"REPRODUCED ✓ — Severity: HIGH — Confidence: 94%" },
  { id:17, ts:"00:05.9", agent:"patch_architect",level:"info",    msg:"Generating minimal fix for divide()…" },
  { id:18, ts:"00:06.8", agent:"patch_architect",level:"success", msg:"Patch ready — 2 lines changed in mathutils/core.py" },
  { id:19, ts:"00:06.9", agent:"test_generator", level:"info",    msg:"Writing failing→passing unit test…" },
  { id:20, ts:"00:07.5", agent:"test_generator", level:"success", msg:"test_divide_zero_raises_error: FAIL→PASS ✓" },
  { id:21, ts:"00:07.6", agent:"orchestrator",   level:"success", msg:"Pipeline complete — evidence bundle ready." },
];

const DEMO_RESULT = {
  investigation: {
    language: "python", dependencies: ["mathutils==1.2.3"],
    reproduction_steps: [
      "pip install mathutils==1.2.3",
      "python -c \"from mathutils import divide; result = divide(10, 0); print(result + 5)\"",
    ],
    expected_behavior: "Raise ZeroDivisionError when denominator is 0",
    error_signatures: ["TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'"],
  },
  sandbox_result: { reproduced: true, exit_code: 1, execution_time_ms: 2314, retry_count: 0,
    stderr: `Traceback (most recent call last):
  File "<string>", line 1, in <module>
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'`,
    stdout: "",
  },
  crash_location: {
    file_path: "mathutils/core.py", line_number: 14,
    function_name: "divide",
    stack_trace: `File "<string>", line 1, in <module>
  result = divide(10, 0)
File "mathutils/core.py", line 14, in divide
  return a / b
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'`,
    failing_snippet: `def divide(a, b):
    if b == 0:
        return None   # ← BUG: should raise or be documented
    return a / b`,
  },
  verdict: {
    reproduced: true, severity: "high", confidence: 0.94,
    reasoning: "The TypeError is directly triggered by the None return from divide(). The root cause is the silent None return on zero denominator — callers have no way to distinguish a valid None from an error.",
    suggested_labels: ["bug", "silent-failure", "needs-docs"],
  },
  patch: {
    original_code: `def divide(a, b):
    if b == 0:
        return None
    return a / b`,
    fixed_code: `def divide(a, b):
    if b == 0:
        raise ZeroDivisionError("divide() called with denominator 0")
    return a / b`,
    git_diff: `--- a/mathutils/core.py
+++ b/mathutils/core.py
@@ -11,7 +11,7 @@ def divide(a, b):
     \"\"\"Divide a by b.\"\"\"
     if b == 0:
-        return None
+        raise ZeroDivisionError("divide() called with denominator 0")
     return a / b`,
    explanation: "The function silently returned None on zero denominator, causing opaque TypeErrors downstream. The fix raises ZeroDivisionError explicitly, giving callers a clear contract and a meaningful error message.",
    files_modified: ["mathutils/core.py"],
  },
  test_output: {
    test_name: "test_divide_zero_raises_error",
    before_result: "FAIL",
    after_result: "PASS",
    framework: "pytest",
    test_code: `import pytest
from mathutils.core import divide

class TestDivide:
    def test_divide_zero_raises_error(self):
        # Arrange / Act / Assert
        with pytest.raises(ZeroDivisionError, match="denominator 0"):
            divide(10, 0)

    def test_divide_normal_returns_float(self):
        assert divide(10, 2) == 5.0

    def test_divide_negative_denominator(self):
        assert divide(-10, 2) == -5.0`,
  },
};

// ── Utilities ─────────────────────────────────────────────────────────────────
const AGENT_META = {
  safety_proxy:   { label: "Safety Proxy",    color: "#a78bfa", icon: "🛡" },
  investigator:   { label: "Investigator",    color: "#38bdf8", icon: "🔍" },
  github:         { label: "GitHub",          color: "#f0f6ff", icon: "🐙" },
  sandbox_pilot:  { label: "Sandbox Pilot",   color: "#fb923c", icon: "⬡" },
  crash_analyzer: { label: "Crash Analyzer",  color: "#f472b6", icon: "💥" },
  verdict_guard:  { label: "Verdict Guard",   color: "#facc15", icon: "⚖" },
  patch_architect:{ label: "Patch Architect", color: "#34d399", icon: "🔧" },
  test_generator: { label: "Test Generator",  color: "#60a5fa", icon: "✅" },
  orchestrator:   { label: "Orchestrator",    color: "#94a3b8", icon: "◎" },
};

const SEVERITY_STYLE = {
  critical: { bg: "#7f1d1d", border: "#ef4444", text: "#fca5a5", label: "CRITICAL" },
  high:     { bg: "#78350f", border: "#f97316", text: "#fdba74", label: "HIGH" },
  medium:   { bg: "#713f12", border: "#eab308", text: "#fde047", label: "MEDIUM" },
  low:      { bg: "#052e16", border: "#22c55e", text: "#86efac", label: "LOW" },
};

const PIPELINE_STEPS = [
  { id: "investigator",    label: "Investigate" },
  { id: "sandbox_pilot",   label: "Sandbox" },
  { id: "crash_analyzer",  label: "Analyze" },
  { id: "verdict_guard",   label: "Verdict" },
  { id: "patch_architect", label: "Patch" },
  { id: "test_generator",  label: "Test" },
];

// ── Sub-components ────────────────────────────────────────────────────────────

function AgentBadge({ agent }) {
  const meta = AGENT_META[agent] || { label: agent, color: "#94a3b8", icon: "◉" };
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 4,
      padding: "1px 7px", borderRadius: 99,
      background: meta.color + "22", border: `1px solid ${meta.color}44`,
      fontSize: 11, fontFamily: "monospace", color: meta.color,
      whiteSpace: "nowrap",
    }}>
      {meta.icon} {meta.label}
    </span>
  );
}

function LevelDot({ level }) {
  const c = { info: "#64748b", warn: "#f59e0b", error: "#ef4444", success: "#22c55e" }[level] || "#64748b";
  return <span style={{ display:"inline-block", width:6, height:6, borderRadius:"50%", background:c, flexShrink:0, marginTop:3 }} />;
}

function TerminalLog({ logs, autoScroll }) {
  const ref = useRef(null);
  useEffect(() => {
    if (autoScroll && ref.current) ref.current.scrollTop = ref.current.scrollHeight;
  }, [logs, autoScroll]);

  return (
    <div ref={ref} style={{
      background: "#0a0e1a", borderRadius: 8, padding: "12px 14px",
      fontFamily: "monospace", fontSize: 12, lineHeight: 1.7,
      height: 280, overflowY: "auto", border: "1px solid #1e293b",
    }}>
      {logs.length === 0 && (
        <span style={{ color: "#334155" }}>Awaiting pipeline start…</span>
      )}
      {logs.map(log => (
        <div key={log.id} style={{ display: "flex", gap: 10, alignItems: "flex-start", marginBottom: 2 }}>
          <span style={{ color: "#334155", minWidth: 60, flexShrink: 0 }}>{log.ts}</span>
          <LevelDot level={log.level} />
          <AgentBadge agent={log.agent} />
          <span style={{ color: log.level === "error" ? "#fca5a5" : log.level === "success" ? "#86efac" : "#94a3b8" }}>
            {log.msg}
          </span>
        </div>
      ))}
    </div>
  );
}

function PipelineProgress({ currentAgent, status }) {
  const activeIdx = PIPELINE_STEPS.findIndex(s => s.id === currentAgent);
  const done = status === "complete";

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 0, overflowX: "auto", paddingBottom: 4 }}>
      {PIPELINE_STEPS.map((step, i) => {
        const meta = AGENT_META[step.id];
        const isActive = step.id === currentAgent;
        const isComplete = done || i < activeIdx;
        const isPending = !isActive && !isComplete;

        return (
          <div key={step.id} style={{ display: "flex", alignItems: "center", gap: 0 }}>
            <div style={{
              display: "flex", flexDirection: "column", alignItems: "center", gap: 4,
              minWidth: 80,
            }}>
              <div style={{
                width: 32, height: 32, borderRadius: "50%",
                display: "flex", alignItems: "center", justifyContent: "center",
                fontSize: 14,
                background: isComplete ? meta.color + "33" : isActive ? meta.color + "22" : "#0f172a",
                border: `2px solid ${isComplete ? meta.color : isActive ? meta.color : "#1e293b"}`,
                boxShadow: isActive ? `0 0 12px ${meta.color}66` : "none",
                transition: "all 0.3s",
                color: isComplete ? meta.color : isActive ? meta.color : "#334155",
              }}>
                {isComplete ? "✓" : meta.icon}
              </div>
              <span style={{
                fontSize: 10, color: isPending ? "#334155" : meta.color,
                fontFamily: "monospace", textAlign: "center",
              }}>{step.label}</span>
            </div>
            {i < PIPELINE_STEPS.length - 1 && (
              <div style={{
                height: 2, width: 20, flexShrink: 0, marginBottom: 18,
                background: i < activeIdx || done ? "#334155" : "#0f172a",
                transition: "background 0.5s",
              }} />
            )}
          </div>
        );
      })}
    </div>
  );
}

function CodeBlock({ code, language = "", highlightLine = null }) {
  const lines = code.split("\n");
  return (
    <div style={{
      background: "#070c18", borderRadius: 8, overflow: "hidden",
      border: "1px solid #1e293b", fontFamily: "monospace", fontSize: 12.5,
    }}>
      {language && (
        <div style={{
          background: "#0f172a", padding: "4px 12px",
          color: "#475569", fontSize: 11, borderBottom: "1px solid #1e293b",
        }}>{language}</div>
      )}
      <div style={{ padding: "10px 0", overflowX: "auto" }}>
        {lines.map((line, i) => {
          const lineNum = i + 1;
          const isHighlight = highlightLine && lineNum === highlightLine;
          return (
            <div key={i} style={{
              display: "flex", gap: 12,
              padding: "0 14px",
              background: isHighlight ? "#7f1d1d44" : "transparent",
              borderLeft: isHighlight ? "3px solid #ef4444" : "3px solid transparent",
            }}>
              <span style={{ color: "#1e3a5f", minWidth: 20, textAlign: "right", userSelect: "none" }}>{lineNum}</span>
              <span style={{ color: isHighlight ? "#fca5a5" : "#94a3b8" }}>
                {isHighlight && <span style={{ color: "#ef4444", marginRight: 4 }}>🚨</span>}
                {line || "\u00A0"}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DiffBlock({ diff }) {
  const lines = diff.split("\n");
  return (
    <div style={{
      background: "#070c18", borderRadius: 8, overflow: "hidden",
      border: "1px solid #1e293b", fontFamily: "monospace", fontSize: 12.5,
    }}>
      <div style={{
        background: "#0f172a", padding: "4px 12px",
        color: "#475569", fontSize: 11, borderBottom: "1px solid #1e293b",
      }}>patch.diff</div>
      <div style={{ padding: "10px 0", overflowX: "auto" }}>
        {lines.map((line, i) => {
          let color = "#64748b";
          let bg = "transparent";
          if (line.startsWith("+") && !line.startsWith("+++")) { color = "#86efac"; bg = "#052e1622"; }
          if (line.startsWith("-") && !line.startsWith("---")) { color = "#fca5a5"; bg = "#7f1d1d22"; }
          if (line.startsWith("@@")) color = "#93c5fd";
          if (line.startsWith("---") || line.startsWith("+++")) color = "#475569";
          return (
            <div key={i} style={{ padding: "0 14px", background: bg, color }}>{line || "\u00A0"}</div>
          );
        })}
      </div>
    </div>
  );
}

function SeverityBadge({ severity }) {
  const s = SEVERITY_STYLE[severity] || SEVERITY_STYLE.medium;
  return (
    <span style={{
      display: "inline-block", padding: "3px 10px", borderRadius: 99,
      background: s.bg, border: `1px solid ${s.border}`,
      color: s.text, fontSize: 11, fontWeight: 600, letterSpacing: 1,
      fontFamily: "monospace",
    }}>{s.label}</span>
  );
}

function MetricCard({ label, value, sub, color = "#38bdf8" }) {
  return (
    <div style={{
      background: "#0d1526", border: "1px solid #1e293b",
      borderRadius: 10, padding: "14px 16px", flex: 1, minWidth: 100,
    }}>
      <div style={{ fontSize: 11, color: "#475569", marginBottom: 4, fontFamily: "monospace" }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 600, color, fontFamily: "monospace" }}>{value}</div>
      {sub && <div style={{ fontSize: 11, color: "#475569", marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

function Panel({ title, children, action }) {
  return (
    <div style={{
      background: "#0a1020", border: "1px solid #1e293b",
      borderRadius: 12, overflow: "hidden", marginBottom: 16,
    }}>
      <div style={{
        display: "flex", justifyContent: "space-between", alignItems: "center",
        padding: "10px 16px", borderBottom: "1px solid #1e293b",
        background: "#0d1526",
      }}>
        <span style={{ color: "#e2e8f0", fontSize: 13, fontWeight: 600, fontFamily: "monospace" }}>
          {title}
        </span>
        {action}
      </div>
      <div style={{ padding: 16 }}>{children}</div>
    </div>
  );
}

// ── Main App ──────────────────────────────────────────────────────────────────

export default function App() {
  const [phase, setPhase] = useState("idle");
  const [logs, setLogs] = useState([]);
  const [currentAgent, setCurrentAgent] = useState(null);
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState("terminal");
  const [logIdx, setLogIdx] = useState(0);
  const [jobId, setJobId] = useState(null);
  const pollRef = useRef(null);

  // Cleanup polling interval on unmount
  useEffect(() => () => {
    if (pollRef.current) clearInterval(pollRef.current);
  }, []);

  const API_URL = "http://localhost:8000";

  const runAnalysis = useCallback(async (useDemo = false) => {
    const issueToAnalyze = DEMO_ISSUE;

    if (useDemo) {
      setPhase("running");
      setLogs([]);
      setResult(null);
      setCurrentAgent("investigator");
      setLogIdx(0);
      setActiveTab("terminal");
    } else {
      try {
        setPhase("running");
        setLogs([]);
        setResult(null);
        setCurrentAgent("investigator");
        setActiveTab("terminal");

        const response = await fetch(`${API_URL}/api/analyze`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ issue_text: issueToAnalyze }),
        });

        if (!response.ok) throw new Error("Failed to submit issue");
        const { job_id } = await response.json();
        setJobId(job_id);

        let lastLogCount = 0;
        const pollInterval = setInterval(async () => {
          try {
            const statusResp = await fetch(`${API_URL}/api/status/${job_id}`);
            if (!statusResp.ok) return;
            const job = await statusResp.json();

            if (job.logs && job.logs.length > lastLogCount) {
              const newLogs = job.logs.slice(lastLogCount).map((log, idx) => ({
                id: lastLogCount + idx,
                ts: `${String(Math.floor((lastLogCount + idx) * 0.4)).padStart(2, "0")}:00.${(lastLogCount + idx) % 10}`,
                agent: log.agent,
                level: log.level,
                msg: log.message,
              }));
              setLogs(prev => [...prev, ...newLogs]);
              lastLogCount = job.logs.length;
              if (newLogs.length > 0) setCurrentAgent(newLogs[newLogs.length - 1].agent);
            }

            if (job.status === "complete") {
              setPhase("complete");
              setResult({
                investigation: job.investigation,
                sandbox_result: job.sandbox_result,
                crash_location: job.crash_location,
                verdict: job.verdict,
                patch: job.patch,
                test_output: job.test_output,
                pr_url: job.pr_url,
                comment_posted: job.comment_posted,
                repo_files: job.repo_files || {},
              });
              setCurrentAgent("orchestrator");
              setActiveTab("verdict");
              clearInterval(pollInterval);
            } else if (job.status === "failed") {
              setPhase("failed");
              setLogs(prev => [...prev, {
                id: prev.length, ts: "ERROR", agent: "orchestrator", level: "error",
                msg: `Pipeline failed: ${job.error}`,
              }]);
              clearInterval(pollInterval);
            }
          } catch (err) {
            console.error("Polling error:", err);
          }
        }, 500);
        pollRef.current = pollInterval;
      } catch (err) {
        alert(`Error: ${err.message}`);
        setPhase("idle");
      }
    }
  }, []);

  const runDemo = useCallback(() => {
    runAnalysis(true);
  }, [runAnalysis]);

  // Stream demo logs one-by-one
  useEffect(() => {
    if (phase !== "running" || jobId) return; // Skip if real API call
    if (logIdx >= DEMO_LOGS.length) {
      setPhase("complete");
      setResult(DEMO_RESULT);
      setCurrentAgent("orchestrator");
      setActiveTab("verdict");
      return;
    }
    const log = DEMO_LOGS[logIdx];
    const delay = logIdx === 0 ? 300 : 300 + Math.random() * 400;
    const t = setTimeout(() => {
      setLogs(prev => [...prev, log]);
      setCurrentAgent(log.agent);
      setLogIdx(idx => idx + 1);
    }, delay);
    return () => clearTimeout(t);
  }, [phase, logIdx, jobId]);

  // Auto-switch to sandbox tab when sandbox agent becomes active
  useEffect(() => {
    if (currentAgent === "sandbox_pilot" && phase === "running") {
      setActiveTab("sandbox");
    }
  }, [currentAgent, phase]);

  const handleAnalyze = () => {
    if (phase !== "running") runAnalysis(false);
  };

  const downloadBundle = () => {
    if (!result) return;
    const bundle = JSON.stringify({ ...result }, null, 2);
    const blob = new Blob([bundle], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "evidence-bundle.json"; a.click();
    URL.revokeObjectURL(url);
  };

  const TABS = [
    { id: "terminal", label: "Terminal" },
    { id: "sandbox",  label: "🐳 Sandbox" },
    { id: "verdict",  label: "Verdict" },
    { id: "code",     label: "Code" },
    { id: "patch",    label: "Patch" },
    { id: "tests",    label: "Tests" },
  ];

  return (
    <div style={{
      minHeight: "100vh", background: "#060b14",
      fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', monospace",
      color: "#e2e8f0", padding: 0,
    }}>
      {/* ── Header ── */}
      <div style={{
        background: "#07101f", borderBottom: "1px solid #1e293b",
        padding: "0 24px",
        display: "flex", alignItems: "center", justifyContent: "space-between",
        height: 52,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 18 }}>⟳</span>
          <span style={{ fontSize: 15, fontWeight: 700, color: "#f1f5f9", letterSpacing: -0.3 }}>
            The Reproducer
          </span>
          <span style={{
            fontSize: 10, color: "#22c55e", background: "#052e1633",
            border: "1px solid #22c55e44", borderRadius: 99, padding: "1px 7px",
          }}>v1.0</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {phase === "running" && (
            <span style={{
              display: "flex", alignItems: "center", gap: 6,
              fontSize: 11, color: "#fb923c",
            }}>
              <span style={{
                width: 7, height: 7, borderRadius: "50%", background: "#fb923c",
                animation: "pulse 1s ease-in-out infinite",
              }} />
              RUNNING
            </span>
          )}
          {phase === "complete" && (
            <span style={{ fontSize: 11, color: "#22c55e" }}>✓ COMPLETE</span>
          )}
          {result && (
            <button onClick={downloadBundle} style={{
              background: "#0f172a", border: "1px solid #1e293b",
              color: "#94a3b8", fontSize: 11, padding: "4px 12px",
              borderRadius: 6, cursor: "pointer",
            }}>
              ↓ Bundle
            </button>
          )}
        </div>
      </div>

      <style>{`
        @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
        @keyframes fadeIn { from{opacity:0;transform:translateY(4px)} to{opacity:1;transform:translateY(0)} }
        ::-webkit-scrollbar{width:6px;height:6px}
        ::-webkit-scrollbar-track{background:#060b14}
        ::-webkit-scrollbar-thumb{background:#1e293b;border-radius:3px}
        textarea:focus{outline:none}
      `}</style>

      <div style={{ display: "grid", gridTemplateColumns: "340px 1fr", height: "calc(100vh - 52px)" }}>

        {/* ── Left Panel: Input + Pipeline ── */}
        <div style={{
          borderRight: "1px solid #1e293b", padding: 16,
          overflowY: "auto", display: "flex", flexDirection: "column", gap: 14,
        }}>

          {/* GitHub Source + Trigger */}
          <div style={{
            background: "#0a1020", border: "1px solid #1e293b",
            borderRadius: 12, overflow: "hidden",
          }}>
            <div style={{
              padding: "9px 14px", background: "#0d1526",
              borderBottom: "1px solid #1e293b",
              display: "flex", alignItems: "center", gap: 8,
            }}>
              <span style={{ fontSize: 14 }}>🐙</span>
              <span style={{ fontSize: 12, color: "#94a3b8", fontWeight: 600 }}>GITHUB SOURCE</span>
            </div>
            <div style={{ padding: "12px 14px" }}>
              <div style={{
                background: "#070c18", border: "1px solid #1e3a5f",
                borderRadius: 8, padding: "10px 12px", marginBottom: 12,
              }}>
                <div style={{ fontSize: 10, color: "#475569", marginBottom: 4, letterSpacing: 1 }}>REPO</div>
                <div style={{ fontSize: 12, color: "#60a5fa", fontFamily: "monospace" }}>HEAVENLYBEING112/triage</div>
              </div>
              <div style={{
                background: "#070c18", border: "1px solid #1e293b",
                borderRadius: 8, padding: "10px 12px", marginBottom: 12,
                fontSize: 11, color: "#475569", lineHeight: 1.6,
              }}>
                Pipeline runs automatically on GitHub issues via webhook, or click below to trigger manually.
              </div>
              <button
                onClick={handleAnalyze}
                disabled={phase === "running"}
                style={{
                  width: "100%", padding: "9px 0",
                  background: phase === "running" ? "#0f172a" : "#1d4ed8",
                  border: phase === "running" ? "1px solid #1e3a5f" : "1px solid #2563eb",
                  borderRadius: 7, color: phase === "running" ? "#475569" : "#e2e8f0",
                  fontSize: 12, fontWeight: 600, cursor: phase === "running" ? "not-allowed" : "pointer",
                  fontFamily: "inherit", letterSpacing: 0.5,
                  transition: "all 0.2s",
                }}
              >
                {phase === "running" ? "⟳ RUNNING…" : "▶ ANALYZE ISSUE"}
              </button>
            </div>
          </div>

          {/* Pipeline Progress */}
          <div style={{
            background: "#0a1020", border: "1px solid #1e293b",
            borderRadius: 12, padding: "12px 14px",
          }}>
            <div style={{ fontSize: 11, color: "#475569", marginBottom: 10, fontWeight: 600 }}>
              PIPELINE
            </div>
            <PipelineProgress currentAgent={currentAgent} status={phase} />
          </div>

          {/* Metrics (shown after complete) */}
          {result && (
            <div style={{ animation: "fadeIn 0.4s ease" }}>
              <div style={{ fontSize: 11, color: "#475569", marginBottom: 8, fontWeight: 600 }}>
                METRICS
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <MetricCard label="EXEC TIME" value="2.3s" sub="sandbox" color="#fb923c" />
                <MetricCard label="RETRIES" value={result.sandbox_result.retry_count} sub="attempts" color="#a78bfa" />
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                <MetricCard
                  label="CONFIDENCE"
                  value={`${Math.round(result.verdict.confidence * 100)}%`}
                  sub="verdict"
                  color="#22c55e"
                />
                <MetricCard
                  label="SEVERITY"
                  value={result.verdict.severity.toUpperCase()}
                  color={SEVERITY_STYLE[result.verdict.severity]?.border || "#f59e0b"}
                />
              </div>
            </div>
          )}
        </div>

        {/* ── Right Panel: Tabs ── */}
        <div style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>

          {/* Tab Bar */}
          <div style={{
            display: "flex", gap: 0,
            borderBottom: "1px solid #1e293b", background: "#07101f",
            padding: "0 16px",
          }}>
            {TABS.map(tab => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                style={{
                  padding: "12px 16px", background: "none",
                  border: "none", borderBottom: activeTab === tab.id
                    ? "2px solid #3b82f6" : "2px solid transparent",
                  color: activeTab === tab.id ? "#93c5fd" : "#475569",
                  fontSize: 12, fontWeight: 600, cursor: "pointer",
                  fontFamily: "inherit", transition: "all 0.15s",
                }}
              >{tab.label}</button>
            ))}
          </div>

          {/* Tab Content */}
          <div style={{ flex: 1, overflowY: "auto", padding: 16 }}>

            {/* ── Sandbox Tab ── */}
            {activeTab === "sandbox" && (() => {
              const sb = result?.sandbox_result;
              const sandboxLogs = logs.filter(l => l.agent === "sandbox_pilot");
              const isRunning = phase === "running" && currentAgent === "sandbox_pilot";
              const image = result?.investigation
                ? ({ python:"python:3.11-slim", javascript:"node:20-slim", typescript:"node:20-slim", go:"golang:1.22-alpine", java:"eclipse-temurin:21-alpine", rust:"rust:1.77-slim" }[result.investigation.language] || "python:3.11-slim")
                : null;

              return (
                <div style={{ animation: "fadeIn 0.3s ease" }}>

                  {/* Container Info Bar */}
                  <Panel title="🐳 DOCKER CONTAINER">
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, marginBottom: 12 }}>
                      {[
                        { label: "IMAGE",   value: image || "—",          color: "#38bdf8" },
                        { label: "MEMORY",  value: "256 MB",              color: "#a78bfa" },
                        { label: "NETWORK", value: "disabled",            color: "#ef4444" },
                        { label: "USER",    value: "nobody",              color: "#fb923c" },
                        { label: "TMPFS",   value: "/tmp 64 MB",          color: "#64748b" },
                        { label: "CPU",     value: "50% quota",           color: "#64748b" },
                        { label: "EXIT CODE", value: sb ? String(sb.exit_code) : "—",
                          color: !sb ? "#64748b" : sb.exit_code === 0 ? "#22c55e" : "#ef4444" },
                        { label: "EXEC TIME", value: sb ? `${sb.execution_time_ms}ms` : "—", color: "#facc15" },
                      ].map(({ label, value, color }) => (
                        <div key={label} style={{
                          background: "#070c18", border: "1px solid #1e293b",
                          borderRadius: 8, padding: "10px 12px",
                        }}>
                          <div style={{ fontSize: 9, color: "#475569", marginBottom: 3, letterSpacing: 1 }}>{label}</div>
                          <div style={{ fontSize: 12, color, fontFamily: "monospace", fontWeight: 600 }}>{value}</div>
                        </div>
                      ))}
                    </div>

                    {/* Status indicator */}
                    <div style={{
                      display: "flex", alignItems: "center", gap: 10,
                      padding: "8px 12px",
                      background: isRunning ? "#78350f22" : sb ? (sb.exit_code !== 0 ? "#7f1d1d22" : "#052e1622") : "#0f172a",
                      border: `1px solid ${isRunning ? "#f9731644" : sb ? (sb.exit_code !== 0 ? "#ef444444" : "#22c55e44") : "#1e293b"}`,
                      borderRadius: 8,
                    }}>
                      <div style={{
                        width: 8, height: 8, borderRadius: "50%", flexShrink: 0,
                        background: isRunning ? "#fb923c" : sb ? (sb.exit_code !== 0 ? "#ef4444" : "#22c55e") : "#334155",
                        boxShadow: isRunning ? "0 0 8px #fb923c" : "none",
                        animation: isRunning ? "pulse 1s ease-in-out infinite" : "none",
                      }} />
                      <span style={{ fontSize: 12, color: isRunning ? "#fb923c" : sb ? (sb.exit_code !== 0 ? "#fca5a5" : "#86efac") : "#475569" }}>
                        {isRunning ? "Container executing…" :
                          !sb ? "Awaiting sandbox execution…" :
                          sb.exit_code !== 0 ? `✕ Crashed — exit code ${sb.exit_code} — bug reproduced ✓` :
                          `✓ Exited cleanly — exit code 0`}
                      </span>
                      {sb?.retry_count > 0 && (
                        <span style={{
                          marginLeft: "auto", fontSize: 11,
                          color: "#f59e0b", background: "#78350f33",
                          border: "1px solid #f59e0b44", borderRadius: 99,
                          padding: "1px 8px",
                        }}>↺ {sb.retry_count} retr{sb.retry_count === 1 ? "y" : "ies"}</span>
                      )}
                    </div>
                  </Panel>

                  {/* Sandbox-only log stream */}
                  <Panel title="▶ SANDBOX EXECUTION LOG">
                    <div style={{
                      background: "#0a0e1a", borderRadius: 8, padding: "12px 14px",
                      fontFamily: "monospace", fontSize: 12, lineHeight: 1.8,
                      minHeight: 140, maxHeight: 260, overflowY: "auto",
                      border: "1px solid #1e293b",
                    }}>
                      {sandboxLogs.length === 0 ? (
                        <span style={{ color: "#334155" }}>No sandbox activity yet…</span>
                      ) : sandboxLogs.map((log, i) => (
                        <div key={i} style={{ display: "flex", gap: 10, alignItems: "flex-start", marginBottom: 1 }}>
                          <span style={{ color: "#1e3a5f", minWidth: 52, flexShrink: 0 }}>{log.ts}</span>
                          <span style={{
                            width: 6, height: 6, borderRadius: "50%", flexShrink: 0, marginTop: 6,
                            background: { info:"#64748b", warn:"#f59e0b", error:"#ef4444", success:"#22c55e" }[log.level] || "#64748b",
                          }} />
                          <span style={{ color: log.level === "error" ? "#fca5a5" : log.level === "success" ? "#86efac" : log.level === "warn" ? "#fde047" : "#94a3b8" }}>
                            {log.msg}
                          </span>
                        </div>
                      ))}
                    </div>
                  </Panel>

                  {/* stdout / stderr side by side */}
                  {sb && (
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                      <Panel title="STDOUT">
                        <div style={{
                          background: "#070c18", border: "1px solid #1e293b",
                          borderRadius: 8, padding: 12, fontFamily: "monospace",
                          fontSize: 12, color: "#94a3b8", minHeight: 80,
                          maxHeight: 200, overflowY: "auto", whiteSpace: "pre-wrap",
                          wordBreak: "break-all",
                        }}>
                          {sb.stdout || <span style={{ color: "#334155" }}>(empty)</span>}
                        </div>
                      </Panel>
                      <Panel title="STDERR">
                        <div style={{
                          background: "#070c18", border: "1px solid #7f1d1d44",
                          borderRadius: 8, padding: 12, fontFamily: "monospace",
                          fontSize: 12, color: "#fca5a5", minHeight: 80,
                          maxHeight: 200, overflowY: "auto", whiteSpace: "pre-wrap",
                          wordBreak: "break-all",
                        }}>
                          {sb.stderr || <span style={{ color: "#334155" }}>(empty)</span>}
                        </div>
                      </Panel>
                    </div>
                  )}

                  {/* Reproduction steps that were executed */}
                  {result?.investigation?.reproduction_steps?.length > 0 && (
                    <Panel title="EXECUTED STEPS">
                      {result.investigation.reproduction_steps.map((step, i) => (
                        <div key={i} style={{
                          display: "flex", gap: 10, marginBottom: 6,
                          background: "#070c18", border: "1px solid #1e293b",
                          borderRadius: 6, padding: "8px 12px",
                          fontSize: 12,
                        }}>
                          <span style={{
                            color: "#22c55e", minWidth: 18, height: 18,
                            borderRadius: "50%", background: "#052e1633",
                            border: "1px solid #22c55e44",
                            display: "flex", alignItems: "center", justifyContent: "center",
                            fontSize: 10, flexShrink: 0,
                          }}>{i + 1}</span>
                          <code style={{ color: "#93c5fd", whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{step}</code>
                        </div>
                      ))}
                    </Panel>
                  )}

                </div>
              );
            })()}

            {/* ── Terminal Tab ── */}
            {activeTab === "terminal" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                <Panel title="▶ LIVE EXECUTION LOGS">
                  <TerminalLog logs={logs} autoScroll={phase === "running"} />
                </Panel>
                {result?.sandbox_result?.stderr && (
                  <Panel title="STDERR OUTPUT">
                    <CodeBlock code={result.sandbox_result.stderr} language="stderr" />
                  </Panel>
                )}
              </div>
            )}

            {/* ── Verdict Tab ── */}
            {activeTab === "verdict" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result ? (
                  <div style={{ color: "#334155", fontSize: 13, padding: 20, textAlign: "center" }}>
                    Run analysis to see verdict
                  </div>
                ) : (
                  <>
                    <Panel title="REPRODUCTION VERDICT">
                      <div style={{ display: "flex", alignItems: "center", gap: 16, marginBottom: 16 }}>
                        <div style={{
                          width: 52, height: 52, borderRadius: "50%",
                          background: result.verdict.reproduced ? "#052e16" : "#1c1917",
                          border: `2px solid ${result.verdict.reproduced ? "#22c55e" : "#f59e0b"}`,
                          display: "flex", alignItems: "center", justifyContent: "center",
                          fontSize: 22,
                        }}>
                          {result.verdict.reproduced ? "✓" : "?"}
                        </div>
                        <div>
                          <div style={{
                            fontSize: 18, fontWeight: 700,
                            color: result.verdict.reproduced ? "#22c55e" : "#f59e0b",
                          }}>
                            BUG {result.verdict.reproduced ? "REPRODUCED" : "NOT REPRODUCED"}
                          </div>
                          <div style={{ display: "flex", gap: 8, marginTop: 6, alignItems: "center" }}>
                            <SeverityBadge severity={result.verdict.severity} />
                            <span style={{ fontSize: 12, color: "#64748b" }}>
                              {Math.round(result.verdict.confidence * 100)}% confidence
                            </span>
                          </div>
                        </div>
                      </div>
                      <div style={{
                        background: "#070c18", border: "1px solid #1e293b",
                        borderRadius: 8, padding: 12,
                        fontSize: 12.5, color: "#94a3b8", lineHeight: 1.7,
                      }}>
                        {result.verdict.reasoning}
                      </div>
                      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
                        {result.verdict.suggested_labels.map(l => (
                          <span key={l} style={{
                            fontSize: 11, padding: "2px 8px", borderRadius: 99,
                            background: "#0f172a", border: "1px solid #1e293b",
                            color: "#60a5fa",
                          }}>#{l}</span>
                        ))}
                      </div>
                    </Panel>

                    <Panel title="CRASH LOCATION">
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginBottom: 12 }}>
                        <div style={{ background: "#070c18", border: "1px solid #1e293b", borderRadius: 8, padding: "10px 12px" }}>
                          <div style={{ fontSize: 10, color: "#475569", marginBottom: 2 }}>FILE</div>
                          <div style={{ fontSize: 12, color: "#f472b6" }}>{result.crash_location.file_path}</div>
                        </div>
                        <div style={{ background: "#070c18", border: "1px solid #1e293b", borderRadius: 8, padding: "10px 12px" }}>
                          <div style={{ fontSize: 10, color: "#475569", marginBottom: 2 }}>LINE</div>
                          <div style={{ fontSize: 12, color: "#ef4444" }}>:{result.crash_location.line_number}</div>
                        </div>
                        <div style={{ background: "#070c18", border: "1px solid #1e293b", borderRadius: 8, padding: "10px 12px", gridColumn: "1/-1" }}>
                          <div style={{ fontSize: 10, color: "#475569", marginBottom: 2 }}>FUNCTION</div>
                          <div style={{ fontSize: 12, color: "#fbbf24" }}>{result.crash_location.function_name}()</div>
                        </div>
                      </div>
                    </Panel>

                    {/* GitHub Panel */}
                    <Panel title="🐙 GITHUB">
                      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                        {result.pr_url ? (
                          <a href={result.pr_url} target="_blank" rel="noreferrer" style={{
                            display: "flex", alignItems: "center", gap: 8,
                            padding: "10px 14px",
                            background: "#052e1622", border: "1px solid #22c55e44",
                            borderRadius: 8, color: "#86efac", fontSize: 12,
                            textDecoration: "none",
                          }}>
                            <span style={{ fontSize: 16 }}>🔀</span>
                            <span>Pull Request opened → <strong>{result.pr_url.split("/").slice(-3).join("/")}</strong></span>
                          </a>
                        ) : (
                          <div style={{
                            padding: "10px 14px", background: "#0f172a",
                            border: "1px solid #1e293b", borderRadius: 8,
                            fontSize: 12, color: "#475569",
                          }}>No PR opened (file path unknown or no token)</div>
                        )}
                        {result.comment_posted && (
                          <div style={{
                            padding: "10px 14px", background: "#0f172a",
                            border: "1px solid #1e293b", borderRadius: 8,
                            fontSize: 12, color: "#86efac",
                          }}>✓ Analysis comment posted to GitHub issue</div>
                        )}
                        {result.repo_files && Object.keys(result.repo_files).length > 0 && (
                          <div>
                            <div style={{ fontSize: 10, color: "#475569", marginBottom: 6, letterSpacing: 1 }}>FILES FETCHED FROM REPO</div>
                            {Object.keys(result.repo_files).map(f => (
                              <div key={f} style={{
                                fontSize: 11, color: "#60a5fa", padding: "4px 10px",
                                background: "#0f172a", border: "1px solid #1e3a5f",
                                borderRadius: 4, marginBottom: 3,
                              }}>📄 {f}</div>
                            ))}
                          </div>
                        )}
                      </div>
                    </Panel>
                  </>
                )}
              </div>
            )}

            {/* ── Code Tab ── */}
            {activeTab === "code" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result ? (
                  <div style={{ color: "#334155", fontSize: 13, padding: 20, textAlign: "center" }}>
                    Run analysis to view code
                  </div>
                ) : (
                  <>
                    <Panel title={`🚨 FAULTY CODE — ${result.crash_location.file_path}`}>
                      <CodeBlock
                        code={result.crash_location.failing_snippet}
                        language={result.investigation.language}
                        highlightLine={3}
                      />
                      <div style={{
                        marginTop: 10, padding: "8px 12px",
                        background: "#7f1d1d22", border: "1px solid #ef444433",
                        borderRadius: 6, fontSize: 12, color: "#fca5a5",
                      }}>
                        🚨 Line {result.crash_location.line_number}: <strong>{result.crash_location.function_name}()</strong> — {result.investigation.error_signatures[0]}
                      </div>
                    </Panel>
                    <Panel title="STACK TRACE">
                      <CodeBlock code={result.crash_location.stack_trace} language="traceback" />
                    </Panel>
                    <Panel title="REPRODUCTION STEPS">
                      {result.investigation.reproduction_steps.map((step, i) => (
                        <div key={i} style={{
                          display: "flex", gap: 10, marginBottom: 8,
                          background: "#070c18", border: "1px solid #1e293b",
                          borderRadius: 6, padding: "8px 12px",
                          fontSize: 12, color: "#94a3b8",
                        }}>
                          <span style={{ color: "#1e3a5f", minWidth: 16, textAlign: "right" }}>{i + 1}</span>
                          <code style={{ color: "#93c5fd" }}>{step}</code>
                        </div>
                      ))}
                    </Panel>
                  </>
                )}
              </div>
            )}

            {/* ── Patch Tab ── */}
            {activeTab === "patch" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result?.patch ? (
                  <div style={{ color: "#334155", fontSize: 13, padding: 20, textAlign: "center" }}>
                    Patch not yet generated
                  </div>
                ) : (
                  <>
                    <Panel title="GIT DIFF PATCH">
                      <DiffBlock diff={result.patch.git_diff} />
                    </Panel>
                    <Panel title="EXPLANATION">
                      <div style={{
                        fontSize: 13, color: "#94a3b8", lineHeight: 1.7,
                        background: "#070c18", border: "1px solid #1e293b",
                        borderRadius: 8, padding: 12,
                      }}>
                        {result.patch.explanation}
                      </div>
                    </Panel>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                      <Panel title="BEFORE (BUGGY)">
                        <CodeBlock code={result.patch.original_code} language={result.investigation.language} />
                      </Panel>
                      <Panel title="AFTER (FIXED)">
                        <CodeBlock code={result.patch.fixed_code} language={result.investigation.language} />
                      </Panel>
                    </div>
                    <Panel title="FILES MODIFIED">
                      {result.patch.files_modified.map(f => (
                        <div key={f} style={{
                          fontSize: 12, color: "#86efac", padding: "6px 10px",
                          background: "#052e1622", border: "1px solid #22c55e33",
                          borderRadius: 6, marginBottom: 4, display: "inline-block",
                        }}>📄 {f}</div>
                      ))}
                    </Panel>
                  </>
                )}
              </div>
            )}

            {/* ── Tests Tab ── */}
            {activeTab === "tests" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result?.test_output ? (
                  <div style={{ color: "#334155", fontSize: 13, padding: 20, textAlign: "center" }}>
                    Tests not yet generated
                  </div>
                ) : (
                  <>
                    <Panel title="TEST RESULTS">
                      <div style={{ display: "flex", gap: 12, marginBottom: 12 }}>
                        <div style={{
                          flex: 1, padding: 14,
                          background: "#7f1d1d22", border: "1px solid #ef444444",
                          borderRadius: 8, textAlign: "center",
                        }}>
                          <div style={{ fontSize: 24, marginBottom: 4 }}>❌</div>
                          <div style={{ fontSize: 12, color: "#fca5a5", fontWeight: 600 }}>BEFORE FIX</div>
                          <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>
                            {result.test_output.before_result}
                          </div>
                        </div>
                        <div style={{
                          display: "flex", alignItems: "center",
                          color: "#334155", fontSize: 18,
                        }}>→</div>
                        <div style={{
                          flex: 1, padding: 14,
                          background: "#052e1633", border: "1px solid #22c55e44",
                          borderRadius: 8, textAlign: "center",
                        }}>
                          <div style={{ fontSize: 24, marginBottom: 4 }}>✅</div>
                          <div style={{ fontSize: 12, color: "#86efac", fontWeight: 600 }}>AFTER FIX</div>
                          <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>
                            {result.test_output.after_result}
                          </div>
                        </div>
                      </div>
                      <div style={{
                        background: "#070c18", border: "1px solid #1e293b",
                        borderRadius: 6, padding: "8px 12px",
                        fontSize: 11, color: "#64748b", display: "flex", gap: 10,
                      }}>
                        <span>Framework: <span style={{ color: "#60a5fa" }}>{result.test_output.framework}</span></span>
                        <span>|</span>
                        <span>Test: <span style={{ color: "#e2e8f0" }}>{result.test_output.test_name}</span></span>
                      </div>
                    </Panel>

                    <Panel title="TEST CODE">
                      <CodeBlock code={result.test_output.test_code} language={result.investigation.language} />
                    </Panel>
                  </>
                )}
              </div>
            )}

          </div>
        </div>
      </div>
    </div>
  );
}
