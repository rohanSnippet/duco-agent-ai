import { useEffect, useMemo, useState } from "react";
import { Activity, ArrowDown, AudioLines, BadgeCheck, CircleAlert, FileText, Play, ShieldCheck, Sparkles, Upload, VolumeX } from "lucide-react";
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
  const [files, setFiles] = useState<{ invoice?: File; mri?: File; estimate?: File; query?: File }>({});
  const [playing, setPlaying] = useState(false);

  useEffect(() => () => window.speechSynthesis?.cancel(), []);
  const total = useMemo(() => result?.claims.reduce((sum, claim) => sum + Number(claim.billed), 0) ?? 0, [result]);

  async function runDemo() {
    setBusy(true); setError("");
    try {
      const params = new URLSearchParams({ scenario, deductible_mode: mode, claim_order: order });
      const response = await fetch(`${API}/api/analyze/demo?${params}`, { method: "POST" });
      if (!response.ok) throw new Error(await response.text());
      setResult(await response.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not run the demo"); }
    finally { setBusy(false); }
  }

  async function runUploads() {
    if (!files.invoice || !files.mri || !files.estimate || !files.query) { setError("Select the PT invoice, MRI report, surgeon estimate, and user query text first."); return; }
    setBusy(true); setError("");
    try {
      const form = new FormData();
      form.set("user_query", await files.query.text());
      form.set("deductible_mode", mode); form.set("claim_order", order); form.set("scenario", scenario);
      form.set("priya_pt_invoice", files.invoice); form.set("aarav_mri_report", files.mri); form.set("surgeon_estimate", files.estimate);
      const response = await fetch(`${API}/api/analyze`, { method: "POST", body: form });
      if (!response.ok) throw new Error(await response.text());
      setResult(await response.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Could not analyze the files"); }
    finally { setBusy(false); }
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
        <a className="brand" href="#top"><span className="brand-mark"><Activity size={20} /></span><span>DuCO<span className="brand-light">·Agent</span></span></a>
        <div className="topbar-right"><span className="private-pill" aria-label="Active planner"><ShieldCheck size={14} />{result?.mode === "live_openai" ? "LIVE OPENAI PLANNER" : "DETERMINISTIC DEMO · NO API KEY"}</span></div>
      </header>
      <section className="hero" id="top">
        <div className="hero-copy">
          <span className="eyebrow"><Sparkles size={14} /> COORDINATION OF BENEFITS</span>
          <h1>Two plans.<br /><em>One clear picture.</em></h1>
          <p>Coordinate household coverage, compare payer order, and estimate each member's share from the documents provided.</p>
          <div className="hero-flags"><span><BadgeCheck size={15} /> Local document processing</span><span><BadgeCheck size={15} /> Mock insurer endpoints</span></div>
        </div>
        <div className="hero-card">
          <div className="case-top"><span className="case-icon"><Activity size={18} /></span><span className="case-status">SAMPLE SCENARIO</span><span className="case-id">ILLUSTRATIVE</span></div>
          <div className="case-person"><span className="person-avatar aarav">AS</span><div><strong>Aarav Sen</strong><small>ACL reconstruction · Plan B first</small></div><span className="case-amount">₹4.5L</span></div>
          <div className="case-person"><span className="person-avatar priya">PS</span><div><strong>Priya Sen</strong><small>Physical therapy · Plan A first</small></div><span className="case-amount">₹30K</span></div>
          <div className="case-divider" />
          <div className="hero-total"><span>Estimated household bill</span><strong>{result ? inr(total) : "₹4,80,000"}</strong></div>
          <div className="case-note">Illustrative estimates · not an insurer decision</div>
        </div>
      </section>

      <section className="workbench panel">
        <div className="panel-title-row"><div><span className="eyebrow">RUN THE ASSESSMENT</span><h2>Case workspace</h2></div><span className="offline-label"><span className="status-dot" /> Offline demo available</span></div>
        <div className="controls-grid">
          <label>Deductible model<select value={mode} onChange={(event) => setMode(event.target.value)}><option value="individual">Individual deductibles</option><option value="family">Family deductible</option></select></label>
          <label>Claim order<select value={order} onChange={(event) => setOrder(event.target.value)}><option value="chronological">Chronological · PT first</option><option value="surgery-first">Surgery first</option></select></label>
          <label>Mock payer response<select value={scenario} onChange={(event) => setScenario(event.target.value)}><option value="standard">Standard authorization</option><option value="additional-info">Request additional information</option></select></label>
        </div>
        <div className="assumption-inline"><CircleAlert size={16} /><span>Plan assumptions: A ₹20,000 deductible · 20% coinsurance · ₹1,00,000 cap; B ₹10,000 · 10% · ₹75,000. Zero prior accumulators, in-network, billed equals allowed.</span></div>
        {mode === "family" && <p className="family-note">Family mode shares each plan's deductible and out-of-pocket accumulator across both spouses. Claim order changes rollover: if surgery runs first, Plan B's ₹10,000 deductible is used before Priya's PT claim. See each claim's before/after accumulator trace.</p>}
        <div className="run-actions"><button className="primary-button" onClick={runDemo} disabled={busy}>{busy ? <span className="spinner" /> : <Sparkles size={17} />}{busy ? "Working through the case…" : "Run sample case"}<ArrowDown size={16} /></button><span className="or-label">OR</span><div className="upload-group"><label className="upload-button"><Upload size={16} />PT invoice<input type="file" accept="image/png,image/jpeg" onChange={(event) => setFiles((prev) => ({ ...prev, invoice: event.target.files?.[0] }))} /></label><label className="upload-button"><Upload size={16} />MRI PDF<input type="file" accept="application/pdf" aria-label="MRI report PDF" onChange={(event) => setFiles((prev) => ({ ...prev, mri: event.target.files?.[0] }))} /></label><label className="upload-button"><Upload size={16} />Estimate<input type="file" accept="image/png,image/jpeg" aria-label="Surgeon estimate image" onChange={(event) => setFiles((prev) => ({ ...prev, estimate: event.target.files?.[0] }))} /></label><label className="upload-button"><Upload size={16} />Query TXT<input type="file" accept="text/plain,.txt" onChange={(event) => setFiles((prev) => ({ ...prev, query: event.target.files?.[0] }))} /></label><button className="secondary-button" onClick={runUploads} disabled={busy}>Analyze selected files</button></div></div>
        {error && <div className="error-box" role="alert">{error}</div>}
      </section>

      {result && <>
        <section className="results-heading"><div><span className="eyebrow">ASSESSMENT RESULTS</span><h2>Your coverage at a glance</h2><p className="result-mode">{result.mode === "live_openai" ? "Live tool-using agent" : "Offline deterministic demo"} · {result.deductible_mode} deductibles · {result.claim_order.replace("-", " ")}</p>{result.status === "needs_user_input" && <p className="result-mode needs-input">Additional information or clearer source details are needed before submission.</p>}</div><div className="out-of-pocket"><small>ESTIMATED PATIENT SHARE</small><strong>{inr(result.cob_summary.patient_total)}</strong><span>under displayed mock assumptions</span></div></section>

        <section className="summary-cards"><article><span className="metric-label">TOTAL BILLED</span><strong>{inr(result.cob_summary.grand_total)}</strong><small>Across both claims</small></article><article><span className="metric-label">MOCK PLANS PAY</span><strong>{inr(result.cob_summary.insurer_total)}</strong><small>Primary + secondary</small></article><article><span className="metric-label">PATIENT SHARE</span><strong className="warm">{inr(result.cob_summary.patient_total)}</strong><small>After coordination</small></article></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">PAYMENT BREAKDOWN</span><h2>Every rupee, routed</h2></div><span className="micro-note">Billed = allowed for this mock simulation</span></div>
          <div className="claim-grid">{result.claims.map((claim) => <article className="claim-card" key={claim.id}><div className="claim-card-head"><div><span className="claim-type">{claim.member === "aarav" ? "SURGERY · UPCOMING" : "PHYSICAL THERAPY · COMPLETED"}</span><h3>{claim.member_name}</h3><p>{claim.description}</p></div><strong>{inr(claim.billed)}</strong></div><div className="code-pills">{claim.codes.map((code) => <span key={code}>{code}</span>)}</div><CostFlow claim={claim} /></article>)}</div>
        </section>

        <section className="section-block split-section"><article className="panel detail-panel"><div className="section-heading"><div><span className="eyebrow">INTAKE & VERIFICATION</span><h2>What the files said</h2></div><FileText size={20} /></div><div className="source-list">{Object.entries(result.extraction.sources).map(([name, source]) => <div className="source-row" key={name}><div><strong>{name === "invoice" ? "PT invoice image" : name === "mri" ? "MRI report PDF" : "Surgeon estimate image"}</strong><small>{source.method}</small></div><span className={source.confidence >= .8 ? "confidence good" : "confidence warn"}>{Math.round(source.confidence * 100)}% confidence</span></div>)}</div><div className="finding-box"><strong>Extracted details</strong><p>{result.extraction.diagnoses.join(" · ") || "No diagnosis text recovered."}</p><p>PT codes suggested: {result.extraction.pt_codes.join(", ") || "not found"}. PT amount: {inr(result.extraction.invoice_total ?? 0)} combined; no per-code split or CPT 97110 units stated.</p><p>Laterality: {result.extraction.laterality}. Candidate ICD-10 families S83.5- and S83.2- require surgeon confirmation.</p></div>{result.extraction.issues.length > 0 && <div className="warning-list">{result.extraction.issues.map((item) => <p key={item}><CircleAlert size={14} />{item}</p>)}</div>}</article>
          <article className="panel detail-panel"><div className="section-heading"><div><span className="eyebrow">COORDINATION RULE</span><h2>Who pays first?</h2></div><ShieldCheck size={20} /></div><div className="order-list"><div className="order-row"><span className="order-number">01</span><div><strong>Aarav · surgery</strong><small>Employee coverage through Plan B</small></div><span className="order-tag">B → A</span></div><div className="order-row"><span className="order-number">02</span><div><strong>Priya · therapy</strong><small>Employee coverage through Plan A</small></div><span className="order-tag">A → B</span></div></div><div className="accum-heading"><strong>Deductible accumulator trail</strong><small>Before → after each adjudication</small></div><div className="accum-list">{result.accumulator_trace.map((item, index) => <div className="accum-row" key={`${String(item.claim_id)}-${index}`}><span>{index + 1}</span><div><strong>{String(item.claim_id)}</strong><small>Plan {String((item.primary as { plan?: string })?.plan)} primary · {String((item.secondary as { plan?: string })?.plan)} secondary</small></div><span className="accum-mode">{String(item.mode)}</span></div>)}</div></article></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">AGENT TRACE</span><h2>How the agent got there</h2></div><span className="trace-count">{result.agent_trace.length} events</span></div><div className="trace-panel">{result.agent_trace.map((event) => <div className={`trace-row trace-${event.kind}`} key={event.index}><span className="trace-index">{String(event.index).padStart(2, "0")}</span><span className="trace-state">{event.from_state ? `${event.from_state} → ${event.to_state}` : event.state}</span><span className="trace-message">{event.detail}{event.tool && <small>Tool · {event.tool}</small>}{event.repair_attempt && <small>Repair attempt {event.repair_attempt}</small>}</span><span className="trace-kind">{event.kind.replace("_", " ")}</span></div>)}</div></section>

        <section className="section-block"><div className="section-heading"><div><span className="eyebrow">PRE-AUTHORIZATION</span><h2>Draft letters for insurer review</h2></div><span className="draft-badge">NOT SUBMITTED</span></div><div className="letter-grid">{result.letters.map((letter) => <article className="letter-card" key={letter.plan}><div className="letter-top"><span className="letter-icon"><FileText size={18} /></span><div><strong>{letter.recipient}</strong><small>{letter.role} · {letter.status.replaceAll("_", " ")}</small></div><button onClick={() => downloadLetter(letter)} aria-label={`Download ${letter.recipient} letter`}>Download PDF</button></div><pre>{letter.body}</pre></article>)}</div></section>

        <section className="section-block audio-panel"><div className="audio-copy"><span className="eyebrow"><AudioLines size={14} /> PATIENT BRIEFING</span><h2>Hear it in plain language</h2><p>Your browser will read the summary aloud. The text stays visible so you can follow along.</p><button className="primary-button" onClick={toggleSpeech}>{playing ? <VolumeX size={17} /> : <Play size={17} />}{playing ? "Pause briefing" : "Play briefing"}</button></div><blockquote>{result.audio_script}</blockquote></section>

        <section className="notice-grid">{result.warnings.map((warning) => <div className="notice" key={warning}><CircleAlert size={15} />{warning}</div>)}</section>
      </>}
      <footer><span>DuCO-Agent · Assessment simulation</span><span>Fictional case data · No insurer submission</span></footer>
    </main>
  );
}
