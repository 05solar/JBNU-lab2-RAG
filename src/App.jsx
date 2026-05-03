import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Cpu,
  FileText,
  Loader2,
  Send,
  Settings2,
  UploadCloud,
} from "lucide-react";

const API_BASE = import.meta.env.VITE_API_BASE ?? "";
const PDF_AGENT = {
  agent_type: "pdf",
  name: "PDF RAG",
  description: "업로드한 PDF 문서 기반 질의응답",
  icon: "📄",
};

function formatScore(score) {
  return Number(score ?? 0).toFixed(3);
}

function Box({ title, icon: Icon, children }) {
  return (
    <section className="box">
      <div className="box-header">
        <span>{Icon ? <Icon size={15} /> : null}</span>
        <b>{title}</b>
        <i />
      </div>
      <div className="box-body">{children}</div>
    </section>
  );
}

function MetricBar({ label, value, max, suffix = "" }) {
  const safeValue = Number(value || 0);
  const width = max > 0 ? Math.min(100, Math.max(0, (safeValue / max) * 100)) : 0;

  return (
    <div className="chart-row">
      <span>{label}</span>
      <div className="chart-track">
        <div style={{ width: `${width}%` }} />
      </div>
      <b>
        {safeValue.toLocaleString()}
        {suffix}
      </b>
    </div>
  );
}

function RetroSlider({ label, value, min, max, step, display, onChange }) {
  const percent = ((Number(value) - min) / (max - min)) * 100;

  return (
    <label className="slider-field">
      <div className="slider-label">
        <span>{label}</span>
        <b>{display ?? value}</b>
      </div>
      <div className="retro-slider">
        <div className="retro-slider-fill" style={{ width: `${percent}%` }} />
        <div className="retro-slider-knob" style={{ left: `${percent}%` }} />
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(event) => onChange(Number(event.target.value))}
        />
      </div>
    </label>
  );
}

function App() {
  const fileInputRef = useRef(null);
  const messagesRef = useRef(null);
  const [clock, setClock] = useState("");
  const [file, setFile] = useState(null);
  const [session, setSession] = useState(null);
  const [question, setQuestion] = useState("");
  const [agents, setAgents] = useState([PDF_AGENT]);
  const [activeAgent, setActiveAgent] = useState("pdf");
  const [messagesByAgent, setMessagesByAgent] = useState({ pdf: [] });
  const [uploading, setUploading] = useState(false);
  const [answering, setAnswering] = useState(false);
  const [error, setError] = useState("");
  const [topK, setTopK] = useState(3);
  const [threshold, setThreshold] = useState(0.25);

  const messages = messagesByAgent[activeAgent] ?? [];
  const activeAgentInfo = agents.find((agent) => agent.agent_type === activeAgent) ?? PDF_AGENT;
  const ready = activeAgent === "pdf" ? Boolean(session?.session_id) : true;
  const assistantMetrics = messages.filter((message) => message.metrics);
  const latestMetrics = assistantMetrics.at(-1)?.metrics;

  const maxValues = useMemo(() => {
    const responseMax = Math.max(1000, ...assistantMetrics.map((m) => m.metrics.response_ms || 0));
    const tokenMax = Math.max(1000, ...assistantMetrics.map((m) => m.metrics.total_tokens || 0));
    return { responseMax, tokenMax };
  }, [assistantMetrics]);

  const status = uploading ? "INDEXING" : ready ? "READY" : "IDLE";

  function updateActiveMessages(updater, agentType = activeAgent) {
    setMessagesByAgent((prev) => {
      const current = prev[agentType] ?? [];
      const next = typeof updater === "function" ? updater(current) : updater;
      return { ...prev, [agentType]: next };
    });
  }

  useEffect(() => {
    const tick = () => {
      const now = new Date();
      setClock(
        `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}:${String(
          now.getSeconds(),
        ).padStart(2, "0")}`,
      );
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    async function loadAgentTabs() {
      try {
        const response = await fetch(`${API_BASE}/api/agents`);
        const data = await response.json();
        const dbAgents = Array.isArray(data.agents) ? data.agents : [];
        setAgents([PDF_AGENT, ...dbAgents]);
      } catch {
        setAgents([PDF_AGENT]);
      }
    }
    loadAgentTabs();
  }, []);

  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [messages, answering]);

  async function handleUpload(event) {
    event.preventDefault();
    if (!file) {
      setError("업로드할 PDF를 선택하세요.");
      return;
    }

    const form = new FormData();
    form.append("file", file);
    setUploading(true);
    setError("");
    updateActiveMessages([], "pdf");
    setSession(null);

    try {
      const response = await fetch(`${API_BASE}/api/upload`, {
        method: "POST",
        body: form,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "PDF 업로드에 실패했습니다.");
      setSession(data);
      updateActiveMessages([
        {
          role: "system",
          content: `문서 분석 완료: ${data.page_count}페이지, ${data.chunk_count}개 청크를 인덱싱했습니다.`,
          sources: [],
        },
      ], "pdf");
    } catch (exc) {
      setError(exc.message);
    } finally {
      setUploading(false);
    }
  }

  async function handleAsk(event) {
    event.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || !ready || answering) return;

    const agentType = activeAgent;
    const currentMessages = messagesByAgent[agentType] ?? [];
    const userMessage = { role: "user", content: trimmed };
    updateActiveMessages((prev) => [...prev, userMessage], agentType);
    setQuestion("");
    setAnswering(true);
    setError("");

    try {
      const response = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: session?.session_id ?? "",
          question: trimmed,
          history: currentMessages.slice(-10).map(({ role, content }) => ({ role, content })),
          top_k: topK,
          threshold,
          agent_type: agentType,
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "답변 생성에 실패했습니다.");
      updateActiveMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: data.answer,
          answerCandidates: data.answer_candidates,
          selectedCandidate: "original",
          sources: data.sources,
          topScore: data.top_score,
          tokens: data.tokens,
          evaluation: data.evaluation,
          safety: data.safety,
          metrics: data.metrics,
        },
      ], agentType);
    } catch (exc) {
      setError(exc.message);
      updateActiveMessages((prev) => [...prev, { role: "assistant", content: `오류: ${exc.message}`, sources: [] }], agentType);
    } finally {
      setAnswering(false);
    }
  }

  function handleSelectCandidate(messageIndex, candidate) {
    updateActiveMessages((prev) =>
      prev.map((message, index) =>
        index === messageIndex
          ? {
              ...message,
              content: candidate.answer,
              selectedCandidate: candidate.id,
            }
          : message,
      ),
    );
  }

  return (
    <>
      <header className="toolbar">
        <div className="brand-mark">
          <Cpu size={19} />
        </div>
        <div className="brand-copy">
          <strong>RAG LAB</strong>
          <span>PDF RETRIEVAL CONSOLE</span>
        </div>
        <div className="toolbar-status">
          <span className={`dot ${status.toLowerCase()}`} />
          {status}
        </div>
        <time>{clock}</time>
      </header>

      <main className="workspace">
        <aside className="left-rail">
          <Box title="PDF 업로드" icon={UploadCloud}>
            <form onSubmit={handleUpload}>
              <button
                className="drop-zone"
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
              >
                <FileText size={26} />
                <strong>{file ? file.name : "PDF 파일 선택"}</strong>
                <span>텍스트 추출 가능한 PDF</span>
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept="application/pdf"
                hidden
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              <button className="retro-button primary" type="submit" disabled={!file || uploading}>
                {uploading ? <Loader2 className="spin" size={16} /> : <UploadCloud size={16} />}
                {uploading ? "인덱싱 중" : "업로드 및 인덱싱"}
              </button>
            </form>
          </Box>

          <Box title="검색 설정" icon={Settings2}>
            <RetroSlider label="Top K" value={topK} min={1} max={10} step={1} onChange={setTopK} />
            <RetroSlider
              label="Threshold"
              value={threshold}
              min={0}
              max={1}
              step={0.05}
              display={threshold.toFixed(2)}
              onChange={setThreshold}
            />
          </Box>

          <Box title="문서 정보" icon={FileText}>
            {session ? (
              <>
                <dl className="doc-stats">
                  <div>
                    <dt>페이지</dt>
                    <dd>{session.page_count}</dd>
                  </div>
                  <div>
                    <dt>청크</dt>
                    <dd>{session.chunk_count}</dd>
                  </div>
                </dl>
                <p className="preview">
                  <b>p.{session.preview_page}</b> {session.preview}
                </p>
              </>
            ) : (
              <p className="muted">PDF를 업로드하면 문서 정보가 표시됩니다.</p>
            )}
          </Box>
        </aside>

        <section className="crt-shell">
          <div className="crt-screen">
            <div className="agent-tabs" role="tablist" aria-label="Agent tabs">
              {agents.map((agent) => (
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeAgent === agent.agent_type}
                  className={activeAgent === agent.agent_type ? "agent-tab active" : "agent-tab"}
                  key={agent.agent_type}
                  onClick={() => setActiveAgent(agent.agent_type)}
                >
                  <span>{agent.icon}</span>
                  <b>{agent.name}</b>
                </button>
              ))}
            </div>
            <div className="crt-titlebar">
              <span>{activeAgentInfo.name}</span>
              <span>TOP-K {topK}</span>
              <span>THRESHOLD {threshold.toFixed(2)}</span>
            </div>

            <div className="crt-messages" ref={messagesRef}>
              {messages.length === 0 ? (
                <div className="empty-terminal">
                  <pre>{`╔════════════════════╗
║   PDF RAG CHAT    ║
╚════════════════════╝`}</pre>
                  <p>PDF를 올린 뒤 질문을 입력하세요.</p>
                </div>
              ) : (
                messages.map((message, index) => (
                  <article className={`terminal-message ${message.role}`} key={`${message.role}-${index}`}>
                    <div className="message-meta">
                      <span>{message.role === "user" ? "USER" : message.role === "assistant" ? "ASSISTANT" : "SYSTEM"}</span>
                      {message.metrics?.response_ms ? <span>{message.metrics.response_ms}ms</span> : null}
                      {message.tokens ? <span>{message.tokens} tokens</span> : null}
                    </div>
                    <p>{message.content}</p>

                    {message.sources?.length > 0 && (
                      <div className="source-list">
                        {message.sources.map((source, sourceIndex) => (
                          <span key={`${source.page}-${sourceIndex}`}>
                            p.{source.page} · {formatScore(source.score)}
                          </span>
                        ))}
                      </div>
                    )}

                    {message.topScore !== undefined && (
                      <div className="raw-score">top score {formatScore(message.topScore)}</div>
                    )}

                {message.evaluation && (
                  <div className="judge-box">
                        <b>평가 LLM · 독립 문서 재검색</b>
                        <span>{message.evaluation.verdict}</span>
                        <small>{message.evaluation.improvement}</small>
                        {message.evaluation.verifier_sources?.length > 0 && (
                          <small>
                            검증 근거{" "}
                            {message.evaluation.verifier_sources
                              .slice(0, 3)
                              .map((source) => `p.${source.page} ${formatScore(source.score)}`)
                              .join(" · ")}
                          </small>
                        )}
                  </div>
                )}

                    {message.answerCandidates?.length > 1 && (
                      <div className="candidate-box">
                        <b>충돌 답변 후보</b>
                        {message.answerCandidates.map((candidate) => (
                          <button
                            type="button"
                            className={message.selectedCandidate === candidate.id ? "candidate selected" : "candidate"}
                            key={candidate.id}
                            onClick={() => handleSelectCandidate(index, candidate)}
                          >
                            <span>{candidate.label}</span>
                            <p>{candidate.answer}</p>
                            <small>{candidate.reason}</small>
                            <em>신뢰도 {candidate.confidence}/100</em>
                          </button>
                        ))}
                      </div>
                    )}
                  </article>
                ))
              )}

              {answering && (
                <div className="terminal-message assistant pending">
                  <Loader2 className="spin" size={18} />
                  답변 생성 후 평가 LLM이 검증 중입니다
                </div>
              )}
            </div>

            <form className="terminal-input" onSubmit={handleAsk}>
              <span>&gt;</span>
              <input
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder={ready ? `${activeAgentInfo.name}에게 질문하세요` : "먼저 PDF를 업로드하세요"}
                disabled={!ready || answering}
              />
              <button type="submit" disabled={!ready || !question.trim() || answering}>
                {answering ? <Loader2 className="spin" size={17} /> : <Send size={17} />}
              </button>
            </form>
          </div>
        </section>

        <aside className="right-rail">
          <Box title="에이전트 안전장치" icon={Activity}>
            {assistantMetrics.at(-1)?.safety ? (
              <div className="safety-grid">
                {[
                  ["호출 횟수", `${assistantMetrics.at(-1).safety.call_count}/${assistantMetrics.at(-1).safety.call_limit}`],
                  ["중복 감지", assistantMetrics.at(-1).safety.duplicate_detected ? "감지" : "정상"],
                  [
                    "토큰 예산",
                    `${assistantMetrics.at(-1).safety.token_total.toLocaleString()}/${assistantMetrics
                      .at(-1)
                      .safety.token_budget.toLocaleString()}`,
                  ],
                  ["시간 제한", assistantMetrics.at(-1).safety.within_timeout ? "정상" : "초과"],
                ].map(([label, value]) => (
                  <div className="safety-cell" key={label}>
                    <span>{label}</span>
                    <b>{value}</b>
                  </div>
                ))}
                <p className={assistantMetrics.at(-1).safety.status === "정상" ? "safety-ok" : "safety-warn"}>
                  {assistantMetrics.at(-1).safety.status}
                </p>
                <p className="muted">{assistantMetrics.at(-1).safety.merge_strategy}</p>
              </div>
            ) : (
              <p className="muted">질문 후 안전장치 상태가 표시됩니다.</p>
            )}
          </Box>

          <Box title="LLM 효율 그래프" icon={BarChart3}>
            {latestMetrics ? (
              <div className="metrics">
                <MetricBar label="응답 시간" value={latestMetrics.response_ms} max={maxValues.responseMax} suffix="ms" />
                <MetricBar label="총 토큰" value={latestMetrics.total_tokens} max={maxValues.tokenMax} />
                <MetricBar
                  label="검색 점수"
                  value={Math.round(Math.min(latestMetrics.top_score || 0, 1) * 100)}
                  max={100}
                  suffix="%"
                />
                <MetricBar label="근거 충실도" value={latestMetrics.grounding_score} max={100} suffix="%" />
                <MetricBar label="답변 품질" value={latestMetrics.answer_quality} max={100} suffix="%" />
                <p className="metric-note">
                  <Activity size={14} /> 답변 LLM + 평가 LLM 결과를 집계합니다.
                </p>
              </div>
            ) : (
              <p className="muted">질문을 하면 효율 지표가 표시됩니다.</p>
            )}
          </Box>

          <Box title="상태 로그" icon={Activity}>
            <div className="status-log">
              <p>API: {API_BASE || "Vite proxy"}</p>
              <p>문서: {session?.filename ?? "없음"}</p>
              <p>메시지: {messages.length}</p>
              <p>상태: {status}</p>
            </div>
          </Box>

          {error && <div className="error-box">{error}</div>}
        </aside>
      </main>

      <footer className="statusbar">
        <span>RAG LAB</span>
        <span>{activeAgentInfo.name}</span>
        <span>
          {activeAgent === "pdf"
            ? session
              ? `${session.page_count}P / ${session.chunk_count} CHUNKS`
              : "WAITING"
            : "DB AGENT READY"}
        </span>
      </footer>
    </>
  );
}

export default App;
