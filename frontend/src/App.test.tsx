import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const demo = {
  mode: "offline_deterministic_demo", scenario: "standard", deductible_mode: "individual", claim_order: "chronological",
  extraction: { invoice_total: "30000.00", surgery_total: "450000.00", pt_codes: ["CPT 97161", "CPT 97110"], diagnoses: ["Complete ACL tear", "Medial meniscus tear"], laterality: "unspecified", issues: ["CPT 97110 timed units are not stated"], sources: { invoice: { method: "synthetic-fixture-replay", confidence: 0.55 } } },
  payer_order: {}, authorization: {},
  claims: [
    { id: "aarav-acl-surgery", member: "aarav", member_name: "Aarav Sen", description: "ACL reconstruction and meniscectomy", billed: "450000.00", allowed: "450000.00", primary_plan: "B", secondary_plan: "A", primary_payment: "396000.00", secondary_payment: "54000.00", patient_share: "0.00", primary_member_share_before_cob: "54000.00", codes: ["CPT 29888", "CPT 29881"], diagnoses: [] },
    { id: "priya-pt", member: "priya", member_name: "Priya Sen", description: "Physical therapy", billed: "30000.00", allowed: "30000.00", primary_plan: "A", secondary_plan: "B", primary_payment: "8000.00", secondary_payment: "18000.00", patient_share: "4000.00", primary_member_share_before_cob: "22000.00", codes: ["CPT 97161", "CPT 97110"], diagnoses: [] },
  ],
  accumulator_trace: [{ claim_id: "priya-pt", mode: "individual", primary: { plan: "A" }, secondary: { plan: "B" } }],
  cob_summary: { grand_total: "480000.00", patient_total: "4000.00", insurer_total: "476000.00" },
  letters: [], audio_script: "For Aarav's surgery, Plan B pays three lakh ninety-six thousand rupees. The mock patient share is zero rupees.",
  agent_trace: [{ index: 1, kind: "transition", state: "EXTRACT", detail: "Local extraction started", from_state: "INTAKE", to_state: "EXTRACT" }],
  warnings: ["Illustrative mock assumptions"],
};

describe("assessment results UI", () => {
  beforeEach(() => {
    cleanup();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: async () => demo }));
    Object.defineProperty(window, "speechSynthesis", { configurable: true, value: { cancel: vi.fn(), speak: vi.fn() } });
    vi.stubGlobal("SpeechSynthesisUtterance", class {
      lang = "";
      rate = 1;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(public text: string) {}
    });
  });

  it("shows assumptions, agent trace, flow reconciliation, and audio controls", async () => {
    render(<App />);
    fireEvent.click(screen.getByRole("button", { name: /run sample case/i }));
    await waitFor(() => expect(screen.getByText("Your coverage at a glance")).toBeInTheDocument());
    expect(screen.getByText(/Plan assumptions: A ₹20,000 deductible/)).toBeInTheDocument();
    expect(screen.getByText("INTAKE → EXTRACT")).toBeInTheDocument();
    expect(screen.getAllByText("₹3,96,000").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /play briefing/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /play briefing/i }));
    expect(window.speechSynthesis.speak).toHaveBeenCalledOnce();
  });

  it("explains shared family accumulators and rollover", () => {
    render(<App />);
    fireEvent.change(screen.getByLabelText("Deductible model"), { target: { value: "family" } });
    expect(screen.getByText(/Family mode shares each plan's deductible/)).toBeInTheDocument();
    expect(screen.getByText(/Plan B's ₹10,000 deductible is used before Priya's PT claim/)).toBeInTheDocument();
  });
});
