# DuCO-Agent

## Interactive claim investigation

The main composer uses a local Ollama model. Install Ollama for Windows, then run
`ollama pull qwen3:0.6b`. Start the Ollama app (or `ollama serve` if it is stopped).
The default laptop profile uses two inference threads, a 4,096-token context and a
15-second idle unload. Use synthetic cases to check tool selection and factual accuracy.
To use another installed model with structured output support, set
`$env:OLLAMA_MODEL = "your-model-name"` in the PowerShell window that starts the backend.
The backend contacts Ollama on loopback port 11434. The offline household example
remains available without a model. The provider settings for the older intake
endpoint do not select the model for this composer.

Start with a question or attach PDFs, images, or text together. Reply to a card,
upload a requested document, or type a correction. The tab retains history,
document text, duplicate fingerprints and tool results in memory until refreshed.
Financial rows are produced by backend tools using integer paise. The model interprets
evidence and supplies tool arguments. Check those arguments and the estimate against
the actual policy before relying on a result.

`POST /api/investigate` takes multipart `user_query`, `files`, prior `context`,
and optional JSON `interaction`. It returns validated components, tool trace and
the next context. The model may read document excerpts, reconcile actual payments,
estimate one policy or coordinate two evidenced policies. The frontend owns the
layout, Markdown rendering and draft report download. A provider or validation
failure preserves the last successful turn for retry.



DuCO-Agent is a local assessment demo for coordinating two mock employer health plans. It extracts a fictional PT invoice, MRI report, surgeon estimate, and user request; queries simulated insurer services; calculates coordinated benefits; and drafts prior-authorization letters.

> **Assessment demo only.** The insurer responses, coverage rules, and amounts are fictional assumptions. They are not a coverage guarantee, medical opinion, coding determination, or substitute for the actual plan documents and insurer decisions. Letters are drafts for the treating provider to review and sign.

## What the demo shows

- A visible agent state machine, tool calls, validation, repair attempts, and a deliberate `additional_info_needed` insurer response.
- Local PDF/image extraction, amount reconciliation, confidence and missing-information flags.
- Configurable individual or family deductible accumulators and claim order. The default is individual deductibles, zero prior accumulators, and in-network allowed charges equal to billed charges.
- A payment breakdown and Sankey-style flow for each claim, insurer-specific draft letters, and a browser-read patient summary.
- Offline deterministic replay. A live OpenAI Responses API tool loop is optional.

The **Run sample case** action uses the known text that generated the synthetic sample files, so its result is deterministic and fast. Uploading files runs the actual local PDF/image extraction path, including OCR preprocessing and confidence checks.

## Mock coverage assumptions

| Plan | Deductible | Coinsurance | Individual OOP cap |
|---|---:|---:|---:|
| Plan A / Insurer1 | ₹20,000 | 20% | ₹1,00,000 |
| Plan B / Insurer2 | ₹10,000 | 10% | ₹75,000 |

Each plan independently applies its remaining deductible, coinsurance, and OOP cap to the allowed charge. The policyholder's employee plan is primary; the spouse's dependent coverage is secondary. The secondary benefit is limited to the primary member share and the secondary plan's normal benefit. Accumulators are separate by plan and are advanced by that plan's normal adjudication. In family mode the two members share a plan accumulator. Claims are processed by service date where known; the scenario defaults to Priya's completed PT before Aarav's upcoming surgery. The UI lets you change deductible mode and claim order.

The family-deductible option is an explicit alternate assumption, not a fact from the scenario. In that mode both spouses share each plan's deductible and OOP accumulator, and the selected claim order advances the same ledger. With surgery first, Plan B's ₹10,000 deductible is consumed before Priya's PT claim; Plan B then has a larger normal PT benefit and can cover Priya's remaining ₹22,000 member share, producing ₹0 modeled PT OOP. With PT first, Plan B's deductible is still unmet for PT and the default scenario's ₹4,000 PT share remains. The trace exposes the accumulator before and after every claim.

The sample figures under the default individual mode are:

- Aarav's ₹4,50,000 surgery: Plan B pays ₹3,96,000, Plan A pays ₹54,000, and the patient share is ₹0.
- Priya's ₹30,000 PT invoice: Plan A pays ₹8,000, Plan B pays ₹18,000, and the patient share is ₹4,000.

The PT bill supplies only a combined ₹30,000 amount. CPT 97161 and CPT 97110 are suggested from the service descriptions, but there is no per-code charge allocation or 97110 timed-unit count; the demo does not invent either. ICD-10 families S83.5- (ACL) and S83.2- (meniscus) are suggestions for surgeon confirmation only. The estimate's CPT 29881 alongside 29888 may need bundling/edit review. The mock intentionally equates billed and allowed amounts and does not model network rates, exclusions, modifiers, or coding edits.

## Run locally on Windows

Requirements: Python 3.12+, Node.js 22+, and npm. OCR runs locally with RapidOCR; Tesseract is an optional local fallback. No API key is needed for the demo or tests.

### Backend

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

Install Tesseract separately only if you want the fallback OCR engine, then set `TESSERACT_CMD` in `.env` if it is not on `PATH`.

### Frontend

In a second terminal:

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open the local URL printed by Vite. The FastAPI API and interactive docs are at `http://localhost:8000` and `http://localhost:8000/docs`.

### Optional live model

Set `OPENAI_API_KEY` in `backend/.env`. `OPENAI_MODEL` defaults to `gpt-6.2-sol` and can be changed. Only pseudonymized structured facts are sent to the model: uploaded documents, raw OCR text, names, and member/policy IDs remain local. With no key, the UI labels the run as **Offline deterministic demo**.

## API

- `GET /api/health`
- `POST /api/analyze/demo?scenario=standard&deductible_mode=individual&claim_order=chronological`
- `POST /api/analyze` accepts multipart turns with optional `user_query`, repeated `files` (PNG, JPEG, PDF or TXT) and JSON `context` from the preceding turn. Send at least one question, answer or file. A `clarify` response asks for a missing fact; a `resolved` response contains the single-claim result. Context lives in browser memory. The deterministic intake supports payer order, standard cost sharing and authorization drafts. Clear role labels such as `Employee plan: …` and `Dependent plan: …` may also be provided in a document.
- `POST /api/analyze/legacy` retains the original named-file sample upload interface.
- `POST /api/mock/{plan}/eligibility`, `/authorization`, and `/claims` (simulated stateful insurer operations)

The demo can be run with `scenario=additional-info` to see an insurer request missing conservative-treatment details and the agent route back through verification. Missing clinical fields are left as explicit placeholders.

## Tests

```powershell
cd backend
python -m pytest
```

```powershell
cd frontend
npm.cmd test -- --run
```

## Repository workflow

Keep the GitHub repository private. Develop on `feature/intake-agent`, `feature/cob-logic`, and `feature/multi-modal-outputs`; use Conventional Commit messages and PRs into `main`. Do not commit or push directly to `main`. Configure `main` to require PRs and CI checks when the GitHub plan permits it. If branch protection is unavailable, feature-branch-only pushes remain mandatory. Merge PRs with merge commits or rebase; do not squash. Never deploy this assessment demo without explicit approval.


### Live planning across claims

In `backend/.env`, set `LLM_PROVIDER=groq`, `GROQ_MODEL=openai/gpt-oss-120b`, and your local `GROQ_API_KEY`. Restart FastAPI. Alternatively select `openai` with `OPENAI_MODEL` and `OPENAI_API_KEY`, or `offline`. The upload conversation uses local tools for calculations and letter contents. Provider calls receive claim tokens, intent categories, missing field names and completed tool names. Only successful tool selections receive a live planner label. Failed calls fall back for that turn and display a notice.

Try pasting this single message:

    Claim: Surgery
    Which plan pays first?
    Primary: Maple Mutual
    Claim: Therapy
    What will I owe?
    Allowed amount: 8000

Answer the follow-up for the selected claim, switch between claims using **Current claim**, or add another one. Attach documents with one selected claim. Claim facts stay in browser memory until refresh. Each estimate uses the remaining balances confirmed for that claim; the conversation does not automatically roll balances between claims. The existing Run sample case button still follows its separate assessment workflow.
