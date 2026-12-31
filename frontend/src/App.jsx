import { useState, useEffect, useRef, useCallback } from "react";
import {
  DEMO_ISSUE,
  DEMO_LOGS,
  DEMO_RESULT,
  LANGUAGE_IMAGES,
  LANGUAGE_OPTIONS,
  TABS,
} from "./constants/reproducer";
import {
  CodeBlock,
  DiffBlock,
  MetricCard,
  Panel,
  PipelineProgress,
  SeverityBadge,
  TerminalLog,
} from "./components/UiPrimitives";

export default function App() {
  const [phase, setPhase] = useState("idle");
  const [logs, setLogs] = useState([]);
  const [currentAgent, setCurrentAgent] = useState(null);
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState("terminal");
  const [logIdx, setLogIdx] = useState(0);
  const [jobId, setJobId] = useState(null);
  const [issueText, setIssueText] = useState(DEMO_ISSUE);
  const [repoUrl, setRepoUrl] = useState("https://github.com/HEAVENLYBEING112/triage");
  const [languageHint, setLanguageHint] = useState("");
  const pollRef = useRef(null);

  useEffect(() => () => {
    if (pollRef.current) clearInterval(pollRef.current);
  }, []);

  const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

  const runAnalysis = useCallback(async (useDemo = false) => {
    if (pollRef.current) clearInterval(pollRef.current);

    setPhase("running");
    setLogs([]);
    setResult(null);
    setCurrentAgent("investigator");
    setActiveTab("terminal");

    if (useDemo) {
      setJobId(null);
      setLogIdx(0);
      return;
    }

    try {
      const payload = { issue_text: issueText.trim() || DEMO_ISSUE };
      if (repoUrl.trim()) payload.repo_url = repoUrl.trim();
      if (languageHint) payload.language_hint = languageHint;

      const response = await fetch(`${API_URL}/api/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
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
  }, [API_URL, issueText, repoUrl, languageHint]);

  useEffect(() => {
    if (phase !== "running" || jobId) return;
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

  useEffect(() => {
    if (currentAgent === "sandbox_pilot" && phase === "running") {
      setActiveTab("sandbox");
    }
  }, [currentAgent, phase]);

  const downloadBundle = () => {
    if (!result) return;
    const bundle = JSON.stringify({ ...result }, null, 2);
    const blob = new Blob([bundle], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "evidence-bundle.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div style={{
      minHeight: "100vh", background: "#060b14",
      fontFamily: "'JetBrains Mono', 'Fira Code', 'Cascadia Code', monospace",
      color: "#e2e8f0", padding: 0,
    }}>
      {/* Header */}
      <div style={{
        background: "#07101f", borderBottom: "1px solid #1e293b",
        padding: "0 24px", display: "flex", alignItems: "center", justifyContent: "space-between", height: 52,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 18 }}>⟳</span>
          <span style={{ fontSize: 15, fontWeight: 700, color: "#f1f5f9", letterSpacing: -0.3 }}>
            The Reproducer
          </span>
          <span style={{
            fontSize: 10, color: "#22c55e", background: "#052e1633",
            border: "1px solid #22c55e44", borderRadius: 99, padding: "1px 7px",
          }}>v1.1</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {phase === "running" && (
            <span style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: "#fb923c" }}>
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
              color: "#94a3b8", fontSize: 11, padding: "4px 12px", borderRadius: 6, cursor: "pointer",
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
        textarea:focus,input:focus,select:focus{outline:none}
      `}</style>

      <div style={{ display: "grid", gridTemplateColumns: "340px 1fr", height: "calc(100vh - 52px)" }}>
        {/* Left Panel */}
        <div style={{
          borderRight: "1px solid #1e293b", padding: 16,
          overflowY: "auto", display: "flex", flexDirection: "column", gap: 14,
        }}>
          <div style={{ background: "#0a1020", border: "1px solid #1e293b", borderRadius: 12, overflow: "hidden" }}>
            <div style={{
              padding: "9px 14px", background: "#0d1526",
              borderBottom: "1px solid #1e293b", display: "flex", alignItems: "center", gap: 8,
            }}>
              <span style={{ fontSize: 14 }}>🐙</span>
              <span style={{ fontSize: 12, color: "#94a3b8", fontWeight: 600 }}>ISSUE & TARGET</span>
            </div>
            <div style={{ padding: "12px 14px" }}>
              <div style={{ marginBottom: 10 }}>
                <div style={{ fontSize: 10, color: "#475569", marginBottom: 4, letterSpacing: 1 }}>REPO URL</div>
                <input
                  value={repoUrl}
                  onChange={e => setRepoUrl(e.target.value)}
                  placeholder="https://github.com/owner/repo"
                  style={{
                    width: "100%", boxSizing: "border-box",
                    background: "#070c18", border: "1px solid #1e3a5f",
                    borderRadius: 8, padding: "8px 10px",
                    fontSize: 11, color: "#60a5fa", fontFamily: "monospace",
                  }}
                />
              </div>
              <div style={{ marginBottom: 10 }}>
                <div style={{ fontSize: 10, color: "#475569", marginBottom: 4, letterSpacing: 1 }}>LANGUAGE</div>
                <select
                  value={languageHint}
                  onChange={e => setLanguageHint(e.target.value)}
                  style={{
                    width: "100%", boxSizing: "border-box",
                    background: "#070c18", border: "1px solid #1e3a5f",
                    borderRadius: 8, padding: "8px 10px",
                    fontSize: 11, color: "#e2e8f0", fontFamily: "monospace",
                  }}
                >
                  {LANGUAGE_OPTIONS.map(opt => (
                    <option key={opt.value || "auto"} value={opt.value}>{opt.label}</option>
                  ))}
                </select>
              </div>
              <div style={{ marginBottom: 12 }}>
                <div style={{ fontSize: 10, color: "#475569", marginBottom: 4, letterSpacing: 1 }}>ISSUE / CODE SNIPPET</div>
                <textarea
                  value={issueText}
                  onChange={e => setIssueText(e.target.value)}
                  rows={7}
                  style={{
                    width: "100%", boxSizing: "border-box",
                    background: "#070c18", border: "1px solid #1e293b",
                    borderRadius: 8, padding: "8px 10px",
                    fontSize: 11, color: "#cbd5e1", fontFamily: "monospace",
                    resize: "vertical", lineHeight: 1.5,
                  }}
                />
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  onClick={() => phase !== "running" && runAnalysis(false)}
                  disabled={phase === "running"}
                  style={{
                    flex: 1, padding: "9px 0",
                    background: phase === "running" ? "#0f172a" : "#1d4ed8",
                    border: phase === "running" ? "1px solid #1e3a5f" : "1px solid #2563eb",
                    borderRadius: 7, color: phase === "running" ? "#475569" : "#e2e8f0",
                    fontSize: 12, fontWeight: 600, cursor: phase === "running" ? "not-allowed" : "pointer",
                    fontFamily: "inherit", letterSpacing: 0.5,
                  }}
                >
                  {phase === "running" ? "⟳ RUNNING…" : "▶ ANALYZE"}
                </button>
                <button
                  onClick={() => phase !== "running" && runAnalysis(true)}
                  disabled={phase === "running"}
                  style={{
                    padding: "9px 12px", background: "#0f172a",
                    border: "1px solid #1e293b", borderRadius: 7,
                    color: "#94a3b8", fontSize: 11, cursor: phase === "running" ? "not-allowed" : "pointer",
                    fontFamily: "inherit",
                  }}
                >
                  Demo
                </button>
              </div>
            </div>
          </div>

          <div style={{ background: "#0a1020", border: "1px solid #1e293b", borderRadius: 12, padding: "12px 14px" }}>
            <div style={{ fontSize: 11, color: "#475569", marginBottom: 10, fontWeight: 600 }}>PIPELINE</div>
            <PipelineProgress currentAgent={currentAgent} status={phase} />
          </div>

          {result && (
            <div style={{ animation: "fadeIn 0.4s ease" }}>
              <div style={{ fontSize: 11, color: "#475569", marginBottom: 8, fontWeight: 600 }}>METRICS</div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <MetricCard
                  label="EXEC TIME"
                  value={result.sandbox_result ? `${(result.sandbox_result.execution_time_ms / 1000).toFixed(2)}s` : "—"}
                  sub="sandbox"
                  color="#fb923c"
                />
                <MetricCard label="RETRIES" value={result.sandbox_result?.retry_count ?? 0} sub="attempts" color="#a78bfa" />
              </div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
                <MetricCard
                  label="CONFIDENCE"
                  value={result.verdict ? `${Math.round(result.verdict.confidence * 100)}%` : "—"}
                  sub={result.verdict?.severity?.toUpperCase()}
                  color="#22c55e"
                />
                <MetricCard label="TESTS" value={result.test_output?.after_result || "—"} sub={result.test_output?.framework} color="#38bdf8" />
              </div>
            </div>
          )}
        </div>

        {/* Right Panel */}
        <div style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>
          <div style={{ display: "flex", borderBottom: "1px solid #1e293b", background: "#07101f", padding: "0 16px" }}>
            {TABS.map(tab => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                style={{
                  padding: "12px 16px", background: "none",
                  border: "none", borderBottom: activeTab === tab.id ? "2px solid #3b82f6" : "2px solid transparent",
                  color: activeTab === tab.id ? "#93c5fd" : "#475569",
                  fontSize: 12, fontWeight: 600, cursor: "pointer", fontFamily: "inherit",
                }}
              >{tab.label}</button>
            ))}
          </div>

          <div style={{ flex: 1, overflowY: "auto", padding: 16 }}>
            {activeTab === "sandbox" && (() => {
              const sb = result?.sandbox_result;
              const sandboxLogs = logs.filter(l => l.agent === "sandbox_pilot");
              const isRunning = phase === "running" && currentAgent === "sandbox_pilot";
              const image = result?.investigation
                ? (LANGUAGE_IMAGES[result.investigation.language] || "python:3.11-slim")
                : null;

              return (
                <div style={{ animation: "fadeIn 0.3s ease" }}>
                  <Panel title="🐳 SANDBOX ENVIRONMENT">
                    <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, marginBottom: 12 }}>
                      {[
                        { label: "IMAGE", value: image || "—", color: "#38bdf8" },
                        { label: "MEMORY", value: "256 MB", color: "#a78bfa" },
                        { label: "NETWORK", value: "disabled", color: "#ef4444" },
                        { label: "USER", value: "nobody", color: "#fb923c" },
                        { label: "TMPFS", value: "/tmp 64 MB", color: "#64748b" },
                        { label: "CPU", value: "50% quota", color: "#64748b" },
                        { label: "EXIT CODE", value: sb ? String(sb.exit_code) : "—", color: !sb ? "#64748b" : sb.exit_code === 0 ? "#22c55e" : "#ef4444" },
                        { label: "EXEC TIME", value: sb ? `${sb.execution_time_ms}ms` : "—", color: "#facc15" },
                      ].map(({ label, value, color }) => (
                        <div key={label} style={{ background: "#070c18", border: "1px solid #1e293b", borderRadius: 8, padding: "10px 12px" }}>
                          <div style={{ fontSize: 9, color: "#475569", marginBottom: 3, letterSpacing: 1 }}>{label}</div>
                          <div style={{ fontSize: 12, color, fontFamily: "monospace", fontWeight: 600 }}>{value}</div>
                        </div>
                      ))}
                    </div>
                  </Panel>

                  <Panel title="▶ SANDBOX EXECUTION LOG">
                    <TerminalLog logs={sandboxLogs} autoScroll={isRunning} />
                  </Panel>

                  {sb && (
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                      <Panel title="STDOUT"><CodeBlock code={sb.stdout || "(empty)"} /></Panel>
                      <Panel title="STDERR"><CodeBlock code={sb.stderr || "(empty)"} /></Panel>
                    </div>
                  )}
                </div>
              );
            })()}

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

            {activeTab === "verdict" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result?.verdict ? (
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
                          display: "flex", alignItems: "center", justifyContent: "center", fontSize: 22,
                        }}>
                          {result.verdict.reproduced ? "✓" : "?"}
                        </div>
                        <div>
                          <div style={{ fontSize: 18, fontWeight: 700, color: result.verdict.reproduced ? "#22c55e" : "#f59e0b" }}>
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
                        borderRadius: 8, padding: 12, fontSize: 12.5, color: "#94a3b8", lineHeight: 1.7,
                      }}>
                        {result.verdict.reasoning}
                      </div>
                      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
                        {(result.verdict.suggested_labels || []).map(l => (
                          <span key={l} style={{
                            fontSize: 11, padding: "2px 8px", borderRadius: 99,
                            background: "#0f172a", border: "1px solid #1e293b", color: "#60a5fa",
                          }}>#{l}</span>
                        ))}
                      </div>
                    </Panel>

                    {result.crash_location && (
                      <Panel title="CRASH LOCATION">
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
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
                    )}
                  </>
                )}
              </div>
            )}

            {activeTab === "code" && (
              <div style={{ animation: "fadeIn 0.3s ease" }}>
                {!result?.crash_location ? (
                  <div style={{ color: "#334155", fontSize: 13, padding: 20, textAlign: "center" }}>
                    Run analysis to view code
                  </div>
                ) : (
                  <>
                    <Panel title={`🚨 FAULTY CODE — ${result.crash_location.file_path}`}>
                      <CodeBlock
                        code={result.crash_location.failing_snippet || result.sandbox_result?.stderr || ""}
                        language={result.investigation?.language || ""}
                      />
                    </Panel>
                    <Panel title="STACK TRACE">
                      <CodeBlock code={result.crash_location.stack_trace} language="traceback" />
                    </Panel>
                  </>
                )}
              </div>
            )}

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
                        background: "#070c18", border: "1px solid #1e293b", borderRadius: 8, padding: 12,
                      }}>
                        {result.patch.explanation}
                      </div>
                    </Panel>
                    <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                      <Panel title="BEFORE (BUGGY)">
                        <CodeBlock code={result.patch.original_code} language={result.investigation?.language} />
                      </Panel>
                      <Panel title="AFTER (FIXED)">
                        <CodeBlock code={result.patch.fixed_code} language={result.investigation?.language} />
                      </Panel>
                    </div>
                  </>
                )}
              </div>
            )}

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
                          flex: 1, padding: 14, background: "#7f1d1d22",
                          border: "1px solid #ef444444", borderRadius: 8, textAlign: "center",
                        }}>
                          <div style={{ fontSize: 24, marginBottom: 4 }}>❌</div>
                          <div style={{ fontSize: 12, color: "#fca5a5", fontWeight: 600 }}>BEFORE FIX</div>
                          <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>{result.test_output.before_result}</div>
                        </div>
                        <div style={{ display: "flex", alignItems: "center", color: "#334155", fontSize: 18 }}>→</div>
                        <div style={{
                          flex: 1, padding: 14, background: "#052e1633",
                          border: "1px solid #22c55e44", borderRadius: 8, textAlign: "center",
                        }}>
                          <div style={{ fontSize: 24, marginBottom: 4 }}>✅</div>
                          <div style={{ fontSize: 12, color: "#86efac", fontWeight: 600 }}>AFTER FIX</div>
                          <div style={{ fontSize: 11, color: "#64748b", marginTop: 2 }}>{result.test_output.after_result}</div>
                        </div>
                      </div>
                      <div style={{
                        background: "#070c18", border: "1px solid #1e293b",
                        borderRadius: 6, padding: "8px 12px", fontSize: 11, color: "#64748b", display: "flex", gap: 10,
                      }}>
                        <span>Framework: <span style={{ color: "#60a5fa" }}>{result.test_output.framework}</span></span>
                        <span>|</span>
                        <span>Test: <span style={{ color: "#e2e8f0" }}>{result.test_output.test_name}</span></span>
                      </div>
                    </Panel>
                    <Panel title="TEST CODE">
                      <CodeBlock code={result.test_output.test_code} language={result.investigation?.language} />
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
