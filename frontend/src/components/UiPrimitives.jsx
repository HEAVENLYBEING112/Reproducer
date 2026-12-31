import { useEffect, useRef } from "react";
import { AGENT_META, PIPELINE_STEPS, SEVERITY_STYLE } from "../constants/reproducer";

export function AgentBadge({ agent }) {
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

export function LevelDot({ level }) {
  const c = { info: "#64748b", warn: "#f59e0b", error: "#ef4444", success: "#22c55e" }[level] || "#64748b";
  return <span style={{ display: "inline-block", width: 6, height: 6, borderRadius: "50%", background: c, flexShrink: 0, marginTop: 3 }} />;
}

export function TerminalLog({ logs, autoScroll }) {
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

export function PipelineProgress({ currentAgent, status }) {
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
            <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4, minWidth: 80 }}>
              <div style={{
                width: 32, height: 32, borderRadius: "50%",
                display: "flex", alignItems: "center", justifyContent: "center",
                fontSize: 14,
                background: isComplete ? meta.color + "33" : isActive ? meta.color + "22" : "#0f172a",
                border: `2px solid ${isComplete || isActive ? meta.color : "#1e293b"}`,
                boxShadow: isActive ? `0 0 12px ${meta.color}66` : "none",
                transition: "all 0.3s",
                color: isComplete || isActive ? meta.color : "#334155",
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

export function CodeBlock({ code, language = "", highlightLine = null }) {
  const lines = (code || "").split("\n");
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
              display: "flex", gap: 12, padding: "0 14px",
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

export function DiffBlock({ diff }) {
  const lines = (diff || "").split("\n");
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

export function SeverityBadge({ severity }) {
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

export function MetricCard({ label, value, sub, color = "#38bdf8" }) {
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

export function Panel({ title, children, action }) {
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
