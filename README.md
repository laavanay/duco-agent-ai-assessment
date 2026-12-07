# DuCO-Agent — Dual Coverage Coordination of Benefits (COB) Agentic System

**DuCO-Agent** is a stateful, cyclic multi-agent **Coordination of Benefits (COB)** system built with **LangGraph**, **Gemini 2.5 Flash**, **Pydantic v2**, **FastAPI**, **Plotly**, **ReportLab**, **edge-tts**, and **Streamlit**. It ingests multimodal healthcare billing artifacts (crumpled/skewed invoices with handwritten clinical notes, radiology MRI PDFs, photographed surgical estimates, and patient transcripts), infers missing clinical codes via tool-assisted reflection, executes deterministic INR COB math with `decimal.Decimal`, and delivers interactive cost-flow visualizations, compliant Pre-Authorization PDFs, and an Indian English patient audio briefing.

---

## Video Demo

[![DuCO-Agent Walkthrough Demo](assets/demo_preview.gif)](assets/demo_walkthrough.mp4)

> **Full Narrated HD Walkthrough:** Download or play [`assets/demo_walkthrough.mp4`](assets/demo_walkthrough.mp4) (1280×720 MP4, ~96s, narrated by `en-IN-NeerjaNeural`) — click the animated preview above or open the MP4 file directly.

### Demo Chapters
1. **Live Gemini 2.5 Flash CLI Run** — Per-document Vision/PDF telemetry (`0.98`–`1.00` confidence, `0` retries), clinical coding crosswalk, and deterministic INR totals (`₹1,10,100` COB savings).
2. **Tab 1 — Multimodal Case Inputs** — Priya's crumpled/uncoded PT invoice, Aarav's surgical estimate, Kokilaben 3.0T MRI PDF text, and patient transcript.
3. **Tab 2 — Cyclic Control Flow & Audit Trace** — 8-node LangGraph topology across all 3 reflection loops + live `coding_validator` critique and tool-call trace.
4. **Tab 3 — Visual Cost Flow & COB Waterfalls** — Interactive Plotly Sankey, single-vs-dual savings chart (`81.10%` reduction), Sum Insured utilization, MPPR advisory, and itemized `Decimal` waterfalls.
5. **Tab 4 — Pre-Authorization & COB Letters** — Compliance-verified ReportLab PDFs for Insurer2 (Primary), Insurer1 (Secondary COB), and Priya's PT reimbursement packet.
6. **Tab 5 — Patient Audio Briefing** — In-app `en-IN-NeerjaNeural` MP3 player, transcript, and 3-step patient action plan.

---

## Architecture & Cyclic LangGraph Control Flow

Unlike linear `A -> B -> C` chains, DuCO-Agent orchestrates **8 LangGraph nodes** across **3 autonomous cyclic reflection loops**, logging every node transition, tool invocation, critique, and retry into `outputs/execution_trace.json`.

```mermaid
flowchart TD
    START([Start]) --> extract_documents[extract_documents<br/>Gemini 2.5 Flash Vision / PDF]
    extract_documents --> coding_validator{coding_validator<br/>Loop 1: Coding Completeness}
    coding_validator -.->|Missing ICD-10 / CPT| clinical_code_enrichment[clinical_code_enrichment<br/>lookup_clinical_codes + verify_medical_necessity]
    clinical_code_enrichment --> coding_validator

    coding_validator -.->|Coding Verified| cob_strategist[cob_strategist<br/>get_member_policies + check_preauth + calculate_cob_waterfall]
    cob_strategist --> financial_critic{financial_critic<br/>Loop 2: 6 INR & COB Invariants}
    financial_critic -.->|Invariant Violation| cob_strategist

    financial_critic -.->|Math & Order Verified| generate_outputs[generate_outputs<br/>Pre-Auth Letters + Audio Script]
    generate_outputs --> compliance_reviewer{compliance_reviewer<br/>Loop 3: Clinical Evidence Rubric}
    compliance_reviewer -.->|Missing Evidence / Codes| generate_outputs

    compliance_reviewer -.->|All 3 Letters Approved| finalize_artifacts[finalize_artifacts<br/>Sankey + PDFs + MP3 + Trace JSON]
    finalize_artifacts --> END([End])
```

### The 3 Cyclic Reflection Loops

| Loop | Critic / Validator Node | Tooling & Verification Criteria | Self-Correction Action |
| --- | --- | --- | --- |
| **Loop 1 — Clinical Coding Reflection** | `coding_validator` | Detects missing ICD-10/CPT codes (e.g., Priya's uncoded PT bill), unlinked MRI findings, or unverified medical necessity. | Routes to `clinical_code_enrichment`, calls `lookup_clinical_codes` & `verify_medical_necessity`, attaches `M54.50`, `97161`, `97110`, `S83.511A`, `S83.241A`, and re-validates. |
| **Loop 2 — Financial Critic Reflection** | `financial_critic` | Audits Member/Subscriber COB order, exact rupee conservation (`Primary + Secondary + OOP == Billed`), anti-over-insurance, sub-limit & Sum Insured caps, and dual pre-auth flags. | Appends structured `AuditFinding` critiques to `state["audit_feedback"]` and routes back to `cob_strategist` to recompute deterministically. |
| **Loop 3 — Clinical Compliance Reviewer** | `compliance_reviewer` | Inspects every letter against policy numbers, ICD-10/CPT crosswalk, exact `Decimal` INR values, MRI/clinical evidence quotes, and mandatory checklists/signatures. | Returns itemized missing-element feedback to `generate_outputs` to regenerate compliant letters prior to ReportLab PDF rendering. |

---

## Visual Cost Flow & Single-vs-Dual Coverage Savings

![DuCO-Agent Dual Coverage Cost Flow Sankey](outputs/cost_flow_sankey.png)

![Single Insurance OOP vs DuCO-Agent Dual Coverage OOP](outputs/single_vs_dual_savings.png)

---

## Core COB Domain Logic & Deterministic INR Breakdown

All financial calculations execute inside deterministic Python (`src/tools/cob_calculator.py`) using `decimal.Decimal` (`ROUND_HALF_UP`) and Indian numbering formatting (`₹4,50,000`).

### Order of Benefit Determination (Member / Subscriber Rule)
- **Aarav Sen (ACL + Medial Meniscus Surgery — `₹4,50,000`):** Aarav is the Primary Policyholder on **Plan B (Insurer2)** and a Dependent on **Plan A (Insurer1)** → **Plan B pays Primary**, **Plan A pays Secondary**.
- **Priya Sen (Outpatient Physiotherapy — `₹30,000`):** Priya is the Primary Policyholder on **Plan A (Insurer1)** and a Dependent on **Plan B (Insurer2)** → **Plan A pays Primary**, **Plan B pays Secondary**.

### Worked INR Coordination Waterfall

| Claim / Member | Billed | Primary Policy | Primary Paid | Secondary Policy | Secondary Paid | Single-Plan OOP | Dual-COB Final OOP | COB Savings |
| --- | ---: | --- | ---: | --- | ---: | ---: | ---: | ---: |
| **Aarav Sen** (ACL + Meniscus Surgery) | ₹4,50,000 | Plan B — Insurer2 (`POL-INS2-AARAV-4429`) | **₹3,40,000** | Plan A — Insurer1 (`POL-INS1-AARAV-8841-DEP`) | **₹93,500** | ₹1,10,000 | **₹16,500** | **₹93,500 (85.00%)** |
| **Priya Sen** (6 OPD PT Sessions) | ₹30,000 | Plan A — Insurer1 (`POL-INS1-PRIYA-8841`) | **₹4,250** | Plan B — Insurer2 (`POL-INS2-PRIYA-4429-DEP`) | **₹16,600** | ₹25,750 | **₹9,150** | **₹16,600 (64.47%)** |
| **Sen Family Total** | **₹4,80,000** | **Insurer2 Total: ₹3,56,600** | — | **Insurer1 Total: ₹97,750** | — | **₹1,35,750** | **₹25,650** | **₹1,10,100 (81.10%)** |

> **Conservation Invariant:** `₹3,56,600 (Insurer2) + ₹97,750 (Insurer1) + ₹25,650 (Final OOP) = ₹4,80,000 (Total Billed)`.  
> **Clinical & Policy Highlights:**
> - **Deductible Credit Rollover:** Plan A credits the ₹20,000 deductible already satisfied under Plan B for Aarav (`₹0` secondary deductible charged); for Priya, Plan B credits ₹20,000 of its ₹25,000 deductible (`₹5,000` residual applied).
> - **OPD PT Sub-Limit Spillover:** Priya's `₹30,000` bill exceeds Plan A's `₹25,000` PT sub-limit by `₹5,000`; Plan B (`₹30,000` PT cap) absorbs the eligible remaining balance (`₹25,750`).
> - **MPPR Awareness:** Dual arthroscopic procedures (`CPT 29888` + `CPT 29881`) include a Multiple Procedure Payment Reduction advisory note (`50%` on `CPT 29881` = `₹50,000` potential hospital package negotiation reduction).

---

## Multimodal Inputs & Clinical Coding Crosswalk

| Input File | Modality | Extracted Clinical Evidence | Printed Codes | Agent-Inferred / Verified Codes |
| --- | --- | --- | --- | --- |
| [`data/inputs/aarav_mri_report.pdf`](data/inputs/aarav_mri_report.pdf) | Clinical PDF | Complete tear of ACL + displaced bucket-handle medial meniscus tear (Kokilaben Diagnostics) | None | `ICD-10: S83.511A`, `S83.241A` |
| [`data/inputs/surgeon_estimate.jpg`](data/inputs/surgeon_estimate.jpg) | Hospital Photo (JPEG) | Apollo Spectra surgical package (`₹3,50,000` + `₹1,00,000` = `₹4,50,000`) | `CPT 29888`, `CPT 29881` | Verified against MRI diagnoses |
| [`data/inputs/priya_pt_invoice.png`](data/inputs/priya_pt_invoice.png) | Skewed Crumpled Scan (PNG) | 6 PT visits (`₹30,000` unpaid) + handwritten chronic lower back stiffness notes | **None** | `ICD-10: M54.50`, `CPT 97161`, `CPT 97110` |
| [`data/inputs/user_query.txt`](data/inputs/user_query.txt) | Patient Transcript | COB order inquiry, OOP calculation, dual pre-auth request | N/A | Parsed into structured intents |

---

## Generated Multi-Modal Deliverables

| Artifact | Path | Description |
| --- | --- | --- |
| **Interactive Sankey Cost Flow** | [`outputs/cost_flow_sankey.html`](outputs/cost_flow_sankey.html) | Interactive Plotly HTML + static PNG (`outputs/cost_flow_sankey.png`) |
| **Single vs Dual Savings Chart** | [`outputs/single_vs_dual_savings.png`](outputs/single_vs_dual_savings.png) | 300-DPI Matplotlib OOP comparison with `%` savings badges |
| **Aarav Primary Pre-Auth PDF** | [`outputs/letters/preauth_insurer2_planB_aarav_primary.pdf`](outputs/letters/preauth_insurer2_planB_aarav_primary.pdf) | Primary inpatient pre-authorization packet to Insurer2 (Plan B) |
| **Aarav Secondary COB PDF** | [`outputs/letters/preauth_insurer1_planA_aarav_secondary_cob.pdf`](outputs/letters/preauth_insurer1_planA_aarav_secondary_cob.pdf) | Concurrent secondary COB intimation to Insurer1 (Plan A) |
| **Priya PT COB Packet PDF** | [`outputs/letters/cob_claim_packet_priya_pt.pdf`](outputs/letters/cob_claim_packet_priya_pt.pdf) | Post-service reimbursement & COB packet (Insurer1 → Insurer2) |
| **Patient Audio Briefing** | [`outputs/audio_briefing.mp3`](outputs/audio_briefing.mp3) | Indian English neural voice (`en-IN-NeerjaNeural`) + transcript `.txt` |
| **Auditable Execution Trace** | [`outputs/execution_trace.json`](outputs/execution_trace.json) | Step-by-step node transitions, tool calls, and critic loops from a live `gemini-2.5-flash` run |
| **Consolidated Report** | [`outputs/final_report.json`](outputs/final_report.json) | Full structured COB results, policy states, and loop metrics from the live `gemini-2.5-flash` run |

---

## Setup & Usage

### 1. Install Dependencies (Python 3.11 / 3.12)
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY for live Gemini 2.5 Flash Vision parsing
```

### 2. Run the End-to-End CLI Pipeline
```bash
# Live Gemini 2.5 Flash multimodal Vision/PDF extraction (requires GOOGLE_API_KEY in .env)
python main.py

# Offline extraction mode (inspects generated files on disk without an API key)
python main.py --mock
```

### 3. Launch the Interactive Streamlit Dashboard
```bash
streamlit run app.py
```

### 4. Start the Mock Insurance & Clinical Coding FastAPI Service (Optional Standalone)
```bash
uvicorn src.apis.mock_insurer_api:app --reload
```

### 5. Run the Automated Test Suite
```bash
USE_MOCK_EXTRACTION=true pytest -v
```

---

## Repository Structure

```text
duco-agent-ai-assessment/
├── .github/workflows/ci.yml
├── .env.example
├── app.py                              # 5-tab Streamlit dashboard
├── main.py                             # Headless Rich CLI runner
├── requirements.txt
├── assets/                             # Walkthrough video (demo_walkthrough.mp4) & preview GIF
├── data/inputs/                        # Realistic multimodal inputs (PNG, PDF, JPG, TXT)
├── outputs/                            # Sankey HTML/PNG, Savings PNG, PDFs, MP3, Trace JSON
├── src/
│   ├── agents/
│   │   ├── intake_agent.py             # Gemini 2.5 Flash extractor + Loop 1 (Coding Reflection)
│   │   ├── cob_agent.py                # COB Strategist + Loop 2 (Financial Critic)
│   │   ├── compliance_agent.py         # Output Drafter + Loop 3 (Compliance Reviewer)
│   │   └── trace_utils.py              # Auditable execution trace logger
│   ├── apis/
│   │   └── mock_insurer_api.py         # FastAPI endpoints + MockInsurerClient
│   ├── graph/
│   │   └── workflow.py                 # 8-node cyclic LangGraph StateGraph orchestrator
│   ├── mock_data/
│   │   └── generate_inputs.py          # Pillow + ReportLab realistic input generator
│   ├── outputs/
│   │   ├── cost_flow_visual.py         # Plotly Sankey + Matplotlib savings chart
│   │   ├── preauth_generator.py        # Markdown + ReportLab Pre-Auth/COB PDF generator
│   │   └── audio_briefing.py           # edge-tts (en-IN-NeerjaNeural) + gTTS fallback
│   ├── schemas/
│   │   └── models.py                   # Pydantic v2 models & LangGraph AgentState
│   ├── tools/
│   │   └── cob_calculator.py           # Deterministic Decimal COB waterfall & Birthday Rule
│   └── utils/
│       ├── fonts.py                    # Rupee glyph (U+20B9) TTF discovery & registration
│       └── formatting.py               # Indian numbering INR & spoken-word formatters
└── tests/
    ├── test_mock_data_and_apis.py
    ├── test_intake_agent.py
    ├── test_cob_math.py
    ├── test_outputs.py
    └── test_cli_and_e2e.py
```
