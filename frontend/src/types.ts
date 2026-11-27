export type PaymentBreakdown = {
  id: string;
  member: "aarav" | "priya";
  member_name: string;
  description: string;
  billed: string;
  allowed: string;
  primary_plan: "A" | "B";
  secondary_plan: "A" | "B";
  primary_payment: string;
  secondary_payment: string;
  patient_share: string;
  primary_member_share_before_cob: string;
  codes: string[];
  diagnoses: string[];
};

export type AgentEvent = {
  index: number;
  kind: string;
  state: string;
  detail: string;
  from_state?: string;
  to_state?: string;
  tool?: string;
  repair_attempt?: number;
  result?: unknown;
};

export type Letter = {
  plan: "A" | "B";
  recipient: string;
  role: string;
  status: string;
  body: string;
  filename: string;
  pdf_base64: string;
};

export type Analysis = {
  status?: string;
  mode: string;
  scenario: string;
  deductible_mode: string;
  claim_order: string;
  extraction: {
    invoice_total: string | null;
    surgery_total: string | null;
    pt_codes: string[];
    diagnoses: string[];
    laterality: string;
    issues: string[];
    sources: Record<string, { method: string; confidence: number }>;
  };
  payer_order: Record<string, { primary: string; secondary: string }>;
  authorization: Record<string, { status: string; required_documents: string[]; still_missing: string[] }>;
  claims: PaymentBreakdown[];
  accumulator_trace: Array<Record<string, unknown>>;
  letters: Letter[];
  audio_script: string;
  agent_trace: AgentEvent[];
  warnings: string[];
  cob_summary: { grand_total: string; patient_total: string; insurer_total: string };
};
