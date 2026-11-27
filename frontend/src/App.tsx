import { useEffect, useRef, useState } from "react";
import { Square, LoaderCircle, ArrowDown, AudioLines, Plus, Sun, Moon, Send, CircleAlert, FileText, Play, ShieldCheck, Sparkles, VolumeX } from "lucide-react";
import { Cards, type Reply } from "./Interaction";
import CostFlow from "./CostFlow";
import { inr } from "./format";
import type { Analysis, Letter } from "./types";

const API = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";

export default function App() {
  const [result, setResult] = useState<Analysis | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [mode, setMode] = useState("individual");
  const [order, setOrder] = useState("chronological");
  const [scenario, setScenario] = useState("standard");
  const [files, setFiles] = useState<File[]>([]);
  const [context, setContext] = useState<Record<string, unknown>>({});
  const [planner, setPlanner] = useState("");
  const [turns, setTurns] = useState<{ user: string; components: unknown[]; trace: string[] }[]>([]);
  const [playing, setPlaying] = useState(false);

  useEffect(() => () => window.speechSynthesis?.cancel(), []);
  const [question, setQuestion] = useState("");
  const [open, setOpen] = useState(false);
  const [theme, setTheme] = useState(() => localStorage.getItem("duco-theme") ?? (window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  const picker = useRef<HTMLInputElement>(null);

  const composer = useRef<HTMLDivElement>(null);
  const choices = [["Image", ".png,.jpg,.jpeg"], ["PDF document", ".pdf"], ["Text or voice transcript", ".txt"]];
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("duco-theme", theme);
  }, [theme]);
  useEffect(() => {
    function dismiss(e: PointerEvent) {
      if (!composer.current?.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);

  const pending = useRef<AbortController | null>(null);
  const [outgoing, setOutgoing] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => () => pending.current?.abort(), []);

  async function analyze(request: (signal: AbortSignal) => Promise<Response>, message: string, submitted?: string, clearComposer = true) {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setOutgoing(submitted ?? "");
    setBusy(true);
    setOpen(false);
    setError("");
    setStatus(message);
    try {
      const response = await request(controller.signal);
      if (!response.ok) {
        const errorBody = await response.json().catch(() => null);
        throw new Error(typeof errorBody?.detail === "string" ? errorBody.detail : "The request failed. Please retry.");
      }
      const data = await response.json();
      if (!controller.signal.aborted) {
        if (submitted !== undefined) {
          if (!Array.isArray(data?.components) || !data.components.length || !Array.isArray(data.context?.history) || !Array.isArray(data.context?.documents))
            throw new Error("The response could not be displayed. Your inputs are ready to retry.");
          setContext(data.context);
          setPlanner(data.planner);
          setTurns(prev => [...prev, { user: submitted, components: data.components, trace: Array.isArray(data.trace) ? data.trace.filter((v: unknown) => typeof v === "string") : [] }]);
          if (data.analysis) {
            setResult(data.analysis);
          }
          if (clearComposer) { setFiles([]); setQuestion(""); }
          setStatus(data.analysis ? "Analysis complete. Review the results below." : "");
          return;
        }
        setResult(data);
        setStatus("Analysis complete. Review the results below.");
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        setError(err instanceof Error ? err.message : "Analysis failed. Please retry.");
        setStatus("");
      }
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
        setOutgoing("");
      }
    }
  }

  function stop() {
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    setOutgoing("");
    setStatus("Request stopped. Your inputs are ready to use again.");
  }

  function runDemo() {
    const params = new URLSearchParams({ scenario, deductible_mode: mode, claim_order: order });
    return analyze(signal => fetch(`${API}/api/analyze/demo?${params}`, { method: "POST", signal }), "Processing the sample case…");
  }

  async function runUploads(reply?: Reply, attached?: File[]) {
    const selected = attached ?? (reply ? [] : files);
    const message = reply ? "" : question.trim();
    if (!selected.length && !message && !reply) {
      setError("Enter a question or attach a document.");
      return;
    }
    return analyze(async signal => {
      const form = new FormData();
      form.set("user_query", message);
      if (reply) form.set("interaction", JSON.stringify(reply));
      form.set("context", JSON.stringify(context));
      selected.forEach(file => form.append("files", file));
      return fetch(`${API}/api/investigate`, { method: "POST", body: form, signal });
    }, selected.length ? "Reading documents and investigating your case…" : "Reviewing evidence and checking the next step…", [message, ...(reply?.values ?? []), ...selected.map(f => f.name)].filter(Boolean).join(" · "), !reply);
  }

  function toggleSpeech() {
    if (!result) return;
    if (playing) { window.speechSynthesis.cancel(); setPlaying(false); return; }
    if (!("speechSynthesis" in window)) { setError("This browser does not provide speech playback. The full script is shown below."); return; }
    const utterance = new SpeechSynthesisUtterance(result.audio_script);
    utterance.lang = "en-IN";
    utterance.rate = 0.94;
    utterance.onend = () => setPlaying(false);
    utterance.onerror = () => setPlaying(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    setPlaying(true);
  }

  function downloadLetter(letter: Letter) {
    const bytes = Uint8Array.from(atob(letter.pdf_base64), (char) => char.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    const anchor = document.createElement("a"); anchor.href = url; anchor.download = letter.filename; anchor.click(); URL.revokeObjectURL(url);
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#top"><img className="duco-logo" src="/duco.png" alt="" /><span>DuCO<span className="brand-light">·Agent</span></span></a>
        <div className="topbar-right"><button className="theme-control" aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>{theme === "dark" ? <Sun /> : <Moon />}</button><span className="private-pill" aria-label="Active planner"><ShieldCheck size={14} />{planner || (result ? (result.mode === "live_openai" ? "Live OpenAI" : "Deterministic planner") : "Planner ready")}</span></div>
      </header>
      <section className="intake" id="top">
        <h1>Coverage review</h1>
        <p>Start with a bill, a coverage question, or a document. You can add evidence as the investigation progresses.</p>
        {(turns.length > 0 || outgoing) && <section className="case-thread" aria-label="Case conversation">
          {turns.map((turn, index) => <article className="case-turn" key={index}>
            <div className="case-user">{turn.user}</div><span className="case-speaker">DuCO Agent</span>
            <Cards items={turn.components} turn={index} disabled={busy || index !== turns.length - 1} onAnswer={runUploads} />
            {!!turn.trace.length && <details><summary>Tools used</summary><ol>{turn.trace.map((item, i) => <li key={i}>{item}</li>)}</ol></details>}
          </article>)}
          {outgoing && <article className="case-turn" aria-busy="true"><div className="case-user">{outgoing}</div><div className="case-thinking"><LoaderCircle size={16} />{status}</div></article>}
        </section>}
        <div className="composer" ref={composer} onKeyDown={e => { if (e.key === "Escape") { setOpen(false); composer.current?.querySelector("button")?.focus(); } }}>
          <button className="add" disabled={busy} aria-label="Add case input" aria-expanded={open} onClick={() => setOpen(!open)}><Plus /></button>
          {open && <div className="attachment-options" aria-label="Input options">
            {choices.map(([label, accept]) => <button key={label} onClick={() => {
              if (picker.current) { picker.current.accept = accept; picker.current.click(); }
              setOpen(false);
            }}>{label} <small>{accept}</small></button>)}
            <button onClick={() => { setOpen(false); composer.current?.querySelector("textarea")?.focus(); }}>Type or paste a question</button>
          </div>}
          <input hidden multiple ref={picker} type="file" onChange={e => {
            const added = Array.from(e.target.files ?? []);
            setFiles(prev => [...prev, ...added]);
            e.target.value = "";
          }} />
          <textarea readOnly={busy} aria-label="Coverage question" rows={2} placeholder="Ask about a bill or paste your voice transcript…" value={question} onChange={e => setQuestion(e.target.value)} />
          <button className="send" aria-label={busy ? "Stop request" : "Analyze selected files"} title={busy ? "Stop request" : "Send for analysis"} onClick={busy ? stop : () => runUploads()}>{busy ? <Square size={18} fill="currentColor" /> : <Send size={19} />}</button>
        </div>
        <div role="status" className="request-status">{busy && !outgoing && <LoaderCircle size={17} aria-hidden="true" />}{outgoing ? "" : status}</div>
        <div className="file-chips">{files.map((file, key) => <button key={key} disabled={busy} aria-label={`Remove ${file.name}`} onClick={() => setFiles(prev => prev.filter((_, i) => i !== key))}>{file.name} ×</button>)}</div>
        {error && <div role="alert" className="error-box">{error}</div>}
      </section>

      <details className="case-help">
        <summary>Help · How to use DuCO-Agent</summary>
        <ol>
          <li>Choose <strong>Run sample case</strong> to explore the example without adding files.</li>
          <li>For document analysis, use <strong>+</strong> to attach any available image, PDF or text. A typed question alone can start a case.</li>
          <li>Send your question, then answer inline or type a correction. A local Ollama model runs the investigation. The sample below runs offline.</li>
          <li>Check the extracted amounts and missing information before using the estimate. Review the draft letters with your provider.</li>
        </ol>
      </details>

      {/*<section className="workbench panel">
        <div className="panel-title-row"><div><span className="eyebrow">SAMPLE SCENARIO</span><h2>Try the household example</h2></div><span className="offline-label"><span className="status-dot" /> Offline demo available</span></div>
        <div className="controls-grid">
          <label>Deductible model<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="individual">Individual deductibles</option><option value="family">Family deductible</option></select></label>
          <label>Claim order<select value={order} onChange={(event) => setOrder(event.target.value)}><option value="chronological">Chronological · PT first</option><option value="surgery-first">Surgery first</option></select></label>
          <label>Mock payer response<select value={scenario} onChange={(event) => setScenario(event.target.value)}><option value="standard">Standard authorization</option><option value="additional-info">Request additional information</option><option value="denial">Simulated payer denial</option></select></label>
        </div>
        <div className="assumption-inline"><CircleAlert size={16} /><span>Plan assumptions: A ₹20,000 deductible · 20% coinsurance · ₹1,00,000 cap; B ₹10,000 · 10% · ₹75,000. Zero prior accumulators, in-network, billed equals allowed.</span></div>
        {mode === "family" && <p className="family-note">Family mode shares each plan's deductible and out-of-pocket accumulator across both spouses. Claim order changes rollover: if surgery runs first, Plan B's ₹10,000 deductible is used before Priya's PT claim. See each claim's before/after accumulator trace.</p>}
        <div className="run-actions"><button className="primary-button" onClick={runDemo} disabled={busy}>{busy ? <span className="spinner" /> : <Sparkles size={17} />}{busy ? "Working through the case…" : "Run sample case"}<ArrowDown size={16} /></button></div>

      </section>*/}

      {result && <>
        <section className="results-heading"><div><span className="eyebrow">ASSESSMENT RESULTS</span><h2>Your coverage at a glance</h2><p className="result-mode">{result.mode === "live_openai" ? "Live tool-using agent" : "Offline deterministic demo"} · {result.deductible_mode} deductibles · {result.claim_order.replace("-", " ")}</p>{result.status === "needs_user_input" && <p className="result-mode needs-input">Additional information or clearer source details are needed before submission.</p>}</div><div className="out-of-pocket"><small>ESTIMATED PATIENT SHARE</small><strong>{inr(result.cob_summary.patient_total)}</strong><span>under displayed mock assumptions</span></div></section>

        <section className="summary-cards"><article><span className="metric-label">TOTAL BILLED</span><strong>{inr(result.cob_summary.grand_total)}</strong><small>Across both claims</small></article><article><span className="metric-label">MOCK PLANS PAY</span><strong>{inr(result.cob_summary.insurer_total)}</strong><small>Primary + secondary</small></article><article><span className="metric-label">PATIENT SHARE</span><strong className="warm">{inr(result.cob_summary.patient_total)}</strong><small>After coordination</small></article></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">PAYMENT BREAKDOWN</span><h2>Every rupee, routed</h2></div><span className="micro-note">Billed = allowed for this mock simulation</span></div>
          <div className="claim-grid">{result.claims.map((claim) => <article className="claim-card" key={claim.id}><div className="claim-card-head"><div><span className="claim-type">{claim.member === "aarav" ? "SURGERY · UPCOMING" : "PHYSICAL THERAPY · COMPLETED"}</span><h3>{claim.member_name}</h3><p>{claim.description}</p></div><strong>{inr(claim.billed)}</strong></div><div className="code-pills">{claim.codes.map((code) => <span key={code}>{code}</span>)}</div><CostFlow claim={claim} /></article>)}</div>
        </section>

        <section className="section-block split-section"><article className="panel detail-panel"><div className="section-heading"><div><span className="eyebrow">INTAKE & VERIFICATION</span><h2>What the files said</h2></div><FileText size={20} /></div><div className="source-list">{Object.entries(result.extraction.sources).map(([name, source]) => <div className="source-row" key={name}><div><strong>{name === "invoice" ? "PT invoice image" : name === "mri" ? "MRI report PDF" : "Surgeon estimate image"}</strong><small>{source.method}</small></div><span className={source.confidence >= .8 ? "confidence good" : "confidence warn"}>{Math.round(source.confidence * 100)}% confidence</span></div>)}</div><div className="finding-box"><strong>Extracted details</strong><p>{result.extraction.diagnoses.join(" · ") || "No diagnosis text recovered."}</p><p>PT codes suggested: {result.extraction.pt_codes.join(", ") || "not found"}. PT amount: {inr(result.extraction.invoice_total ?? 0)} combined; no per-code split or CPT 97110 units stated.</p><p>Laterality: {result.extraction.laterality}. Candidate ICD-10 families S83.5- and S83.2- require surgeon confirmation.</p></div>{result.extraction.issues.length > 0 && <div className="warning-list">{result.extraction.issues.map((item) => <p key={item}><CircleAlert size={14} />{item}</p>)}</div>}</article>
          <article className="panel detail-panel"><div className="section-heading"><div><span className="eyebrow">COORDINATION RULE</span><h2>Who pays first?</h2></div><ShieldCheck size={20} /></div><div className="order-list"><div className="order-row"><span className="order-number">01</span><div><strong>Aarav · surgery</strong><small>Employee coverage through Plan B</small></div><span className="order-tag">B → A</span></div><div className="order-row"><span className="order-number">02</span><div><strong>Priya · therapy</strong><small>Employee coverage through Plan A</small></div><span className="order-tag">A → B</span></div></div><div className="accum-heading"><strong>Deductible accumulator trail</strong><small>Before → after each adjudication</small></div><div className="accum-list">{result.accumulator_trace.map((item, index) => {
            const primary = item.primary as { plan?: string; before?: { deductible_used?: string; oop_used?: string }; after?: { deductible_used?: string; oop_used?: string } } | undefined;
            const secondary = item.secondary as { plan?: string; before?: { deductible_used?: string; oop_used?: string }; after?: { deductible_used?: string; oop_used?: string } } | undefined;
            return (
              <div className="accum-row" key={`${String(item.claim_id)}-${index}`}>
                <span>{index + 1}</span>
                <div>
                  <strong>{String(item.claim_id)}</strong>
                  <small>Plan {String(primary?.plan)} (primary): Ded {inr(primary?.before?.deductible_used ?? "0")} → {inr(primary?.after?.deductible_used ?? "0")} · OOP {inr(primary?.before?.oop_used ?? "0")} → {inr(primary?.after?.oop_used ?? "0")}</small>
                  <small>Plan {String(secondary?.plan)} (secondary): Ded {inr(secondary?.before?.deductible_used ?? "0")} → {inr(secondary?.after?.deductible_used ?? "0")} · OOP {inr(secondary?.before?.oop_used ?? "0")} → {inr(secondary?.after?.oop_used ?? "0")}</small>
                </div>
                <span className="accum-mode">{String(item.mode)}</span>
              </div>
            );
          })}</div></article></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">AGENT TRACE</span><h2>How the agent got there</h2></div><span className="trace-count">{result.agent_trace.length} events</span></div><div className="trace-panel">{result.agent_trace.map((event) => <div className={`trace-row trace-${event.kind}`} key={event.index}><span className="trace-index">{String(event.index).padStart(2, "0")}</span><span className="trace-state">{event.from_state ? `${event.from_state} → ${event.to_state}` : event.state}</span><span className="trace-message">{event.detail}{event.tool && <small>Tool · {event.tool}</small>}{event.repair_attempt && <small>Repair attempt {event.repair_attempt}</small>}</span><span className="trace-kind">{event.kind.replace("_", " ")}</span></div>)}</div></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">PRE-AUTHORIZATION</span><h2>Draft letters for insurer review</h2></div><span className="draft-badge">NOT SUBMITTED</span></div><div className="letter-grid">{result.letters.map((letter) => <article className="letter-card" key={letter.plan}><div className="letter-top"><span className="letter-icon"><FileText size={18} /></span><div><strong>{letter.recipient}</strong><small>{letter.role} · {letter.status.replaceAll("_", " ")}</small></div><button onClick={() => downloadLetter(letter)} aria-label={`Download ${letter.recipient} letter`}>Download PDF</button></div><pre>{letter.body}</pre></article>)}</div></section>

        <section className="section-block audio-panel"><div className="audio-copy"><span className="eyebrow"><AudioLines size={14} /> PATIENT BRIEFING</span><h2>Hear it in plain language</h2><p>Your browser will read the summary aloud. The text stays visible so you can follow along.</p><button className="primary-button" onClick={toggleSpeech}>{playing ? <VolumeX size={17} /> : <Play size={17} />}{playing ? "Pause briefing" : "Play briefing"}</button></div><blockquote>{result.audio_script}</blockquote></section>

        <section className="notice-grid">{result.warnings.map((warning) => <div className="notice" key={warning}><CircleAlert size={15} />{warning}</div>)}</section>
      </>}
      <footer><span>DuCO-Agent · Assessment simulation</span><span>Fictional case data · No insurer submission</span></footer>
    </main>
  );
}
