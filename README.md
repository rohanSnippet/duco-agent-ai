# DuCO-Agent — Agentic Multimodal Coordination-of-Benefits System

**DuCO-Agent** is an agentic, multimodal AI system that ingests clinical and billing documents (PDF radiology reports, scanned invoices, surgical cost estimates, and natural-language patient queries), coordinates with simulated insurer APIs, reasons through dual-employer Coordination of Benefits (COB) rules, minimizes household out-of-pocket costs, and generates actionable financial breakdowns, draft pre-authorization letters, interactive CostFlow visuals, and plain-language audio briefings.

> **Assessment Notice**: Insurer APIs, coverage terms, and simulated decisions are illustrative mock models for technical evaluation. Draft pre-authorization letters require treating clinician review and signature before submission.

---

## Key Capabilities

1. **Multimodal Document Extraction & OCR Repair**:
   - **Image Scans (`.png`, `.jpg`, `.jpeg`)**: Processed 100% locally via **RapidOCR (ONNX Runtime)** with OpenCV deskewing, SIMD `cv2.medianBlur` denoising, contrast normalization, and targeted band slicing.
   - **PDF Reports (`.pdf`)**: Parsed via **PyMuPDF (`pymupdf`)** to extract diagnoses, anatomical laterality, and clinical findings.
   - **Self-Healing OCR**: Automatically detects low-confidence or unreconciled line items and triggers a high-contrast alternate OCR pass, plus handles comma/period thousands transposition (e.g., `350.000` → `350,000.00`).
2. **9-State Agentic Orchestration & Reflection Loops**:
   - Enforced finite-state machine (`INTAKE` → `EXTRACT` → `VERIFY` → `CODE_LOOKUP` → `ORDER_PAYERS` → `AUTH_CHECK` → `ADJUDICATE` → `VALIDATE` → `GENERATE`) with bounded reflection/repair loops and a `WAITING_FOR_USER` fallback when evidence remains incomplete.
   - Optional **OpenAI Responses API** or **local Ollama** planner loop operating strictly on pseudonymized structured facts (zero PII/PHI leaves the local machine).
3. **Decimal-Precision COB Engine (`Decimal` + `ROUND_HALF_UP`)**:
   - Employee-first primary/secondary payer determination across dual employer plans.
   - Tracks **individual vs. family deductibles**, **coinsurance**, **annual out-of-pocket (OOP) caps**, **secondary benefit caps** (`min(primary_member_share, secondary_normal_benefit)`), and **claim-order effects** (`chronological` vs. `surgery-first`), with full before/after accumulator trails.
   - Enforces mathematical invariants (`primary + secondary + patient == allowed`, non-negative payouts, monotonic accumulators).
4. **Stateful Mock Insurer APIs**:
   - Simulates `standard`, `additional-info` (`additional_info_needed` triggering agent verification), and `denial` scenarios across Plan A and Plan B.
5. **Contextual Conversational Follow-Up & What-If Analysis**:
   - Retains extracted claims, ledger results, and document inventory across turns.
   - Answers follow-up questions (*"What would be my out-of-pocket expense in the end?"*, *"What if we use family deductibles?"*, *"Which plan pays first?"*) directly from verified case results or via local Ollama.
6. **Multimodal Outputs & Aesthetics**:
   - **Interactive CostFlow SVG**: Proportional visual breakdown of primary, secondary, and patient shares.
   - **Pre-Authorization Letters**: Downloadable Base64 PDF drafts addressed to both insurers with CPT codes, diagnoses, and clinician confirmation blocks.
   - **Plain-Language Audio Briefing**: Indian English (`en-IN`) speech synthesis explaining the exact household savings.

---

## System Architecture

```mermaid
flowchart TD
    UI["React + TypeScript UI<br/>(Multimodal Chat + CostFlow Dashboard)"] -->|"Multipart FormData<br/>(Files + Query + Context)"| API["FastAPI Backend<br/>(/api/investigate, /api/analyze)"]

    subgraph LocalMultimodal["Local Multimodal Pipeline (Zero PHI Leaves Host)"]
        OCR["RapidOCR + OpenCV<br/>(Deskew, SIMD Blur, Band Slicing)"]
        PDF["PyMuPDF Parser<br/>(MRI & Clinical Text)"]
        PARSER["Fact Parser & CPT Mapper<br/>(97161, 97110, 29888, 29881)"]
    end

    API --> OCR
    API --> PDF
    OCR --> PARSER
    PDF --> PARSER

    PARSER --> AGENT["9-State Agent Orchestrator<br/>(Reflection, Repair, Invariant Checks)"]
    AGENT <-->|"Eligibility & Prior Auth<br/>(standard / additional-info / denial)"| INS["Mock Insurer APIs<br/>(Plan A & Plan B)"]
    AGENT <-->|"Pseudonymized Tool Loop<br/>(Optional)"| LLM["Local Ollama / OpenAI"]
    AGENT --> COB["Decimal COB Engine<br/>(Deductibles, OOP Caps, Accumulators)"]

    COB --> OUT["Outputs: CostFlow SVG, Pre-Auth PDFs,<br/>Accumulator Trail, Audio Script & Follow-Up Chat"]
    OUT --> UI
```

---

## Agentic Control Flow (9-State Machine)

```mermaid
flowchart LR
    INTAKE --> EXTRACT
    EXTRACT --> VERIFY
    VERIFY -->|"Incomplete / Low Confidence<br/>(Bounded Repair)"| EXTRACT
    VERIFY -->|"Unresolvable"| WAIT["WAITING_FOR_USER"]
    VERIFY -->|"Reconciled"| CODE_LOOKUP
    CODE_LOOKUP --> ORDER_PAYERS
    ORDER_PAYERS --> AUTH_CHECK
    AUTH_CHECK -->|"additional_info_needed"| VERIFY
    AUTH_CHECK --> ADJUDICATE
    ADJUDICATE --> VALIDATE
    VALIDATE -->|"Invariant Failure"| ADJUDICATE
    VALIDATE -->|"All Sums Reconcile"| GENERATE
```

---

## Mock Coverage Terms (Default Configuration)

| Plan | Policyholder Role | Deductible | Coinsurance | Annual OOP Cap |
|---|---|---:|---:|---:|
| **Plan A (Insurer 1)** | Spouse A Primary / Spouse B Dependent | ₹20,000 | 20% | ₹1,00,000 |
| **Plan B (Insurer 2)** | Spouse B Primary / Spouse A Dependent | ₹10,000 | 10% | ₹75,000 |

---

## Run Locally on Windows

**Requirements**: Python 3.12+, Node.js 22+, and npm. OCR runs locally with RapidOCR; no external API keys are required.

### 1. Backend
```powershell
cd backend
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

*(Optional)* Follow the **Local Ollama Setup** section below if you want local LLM reasoning for conversational investigation and follow-up Q&A.

### 2. Local Ollama Setup & Configuration (Free, Offline LLM)

DuCO-Agent uses **Ollama** on `http://127.0.0.1:11434` as its local text planner and conversational assistant (note: images and PDFs are processed locally by RapidOCR/PyMuPDF, so any text-capable Ollama model with structured JSON support works).

1. **Install Ollama**:
   - **Windows / macOS**: Download and run the installer from [https://ollama.com/download](https://ollama.com/download).
   - **Linux / Ubuntu**:
     ```bash
     curl -fsSL https://ollama.com/install.sh | sh
     ```
2. **Pull the Default Model (`qwen3:0.6b`)**:
   ```powershell
   ollama pull qwen3:0.6b
   ```
   *(Lightweight 4-bit model tuned for low-RAM laptops using 2 threads and a 4,096-token context window.)*
3. **Start & Verify Ollama**:
   ```powershell
   ollama serve
   ```
   *(If Ollama is already running in your system tray, `ollama serve` will say the port is in use—that means it's ready. Verify with:)*
   ```powershell
   curl http://127.0.0.1:11434/api/tags
   ```
4. **Configure `backend/.env`** *(gitignored, local only)*:
   Create `backend/.env` and set:
   ```env
   OLLAMA_MODEL=qwen3:0.6b
   LLM_PROVIDER=offline
   ALLOWED_ORIGIN=http://localhost:5173
   ```
   To switch to a different installed Ollama model (e.g., `qwen2.5:1.5b` or `llama3.2:3b`), pull it with `ollama pull <model>` and update `OLLAMA_MODEL=<model>` in `backend/.env`, then restart Uvicorn.

### 3. Frontend
```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open the local URL printed by Vite (typically `http://localhost:5173`). Interactive API docs are available at `http://localhost:8000/docs`.

---

## API Endpoints

- `GET /api/health` — Backend liveness check.
- `POST /api/investigate` — Stateful multimodal chat & document investigation endpoint (returns assistant cards, agent trace, updated context, and full dashboard `analysis` payload).
- `POST /api/analyze/demo?scenario=standard&deductible_mode=individual&claim_order=chronological` — Deterministic replay of the sample scenario (`standard`, `additional-info`, or `denial`).
- `POST /api/analyze` — Single-turn / multi-turn intake investigation endpoint.
- `POST /api/mock/{plan}/eligibility`, `/authorization`, `/claims` — Stateful simulated insurer endpoints.

---

## Running Tests

### Backend Tests (`pytest`)
```powershell
$env:PYTHONPATH="backend"
.\backend\venv\Scripts\python.exe -m pytest backend/tests/
```

### Frontend Tests (`vitest`)
```powershell
cd frontend
npm.cmd test -- --run
```
