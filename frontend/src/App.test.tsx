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

  it("switches themes and retains the preference on remount", () => {
    localStorage.setItem("duco-theme", "light");
    const first = render(<App />);
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
    first.unmount();
    render(<App />);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" })).toBeVisible();
    localStorage.removeItem("duco-theme");
  });

  it("shows pending feedback, aborts the request and allows retry", async () => {
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(() => {}));
    render(<App />);
    const run = screen.getByRole("button", { name: /run sample case/i });
    fireEvent.click(run);
    expect(run).toBeDisabled();
    expect(screen.getByRole("status")).toHaveTextContent("Processing the sample case");
    const signal = vi.mocked(fetch).mock.calls[0][1]?.signal;
    fireEvent.click(screen.getByRole("button", { name: "Stop request" }));
    expect(signal?.aborted).toBe(true);
    expect(run).toBeEnabled();
    fireEvent.click(run);
    await screen.findByText("Your coverage at a glance");
  });

  it("submits case documents from one picker with a typed question", async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({
      components:[{type:"text",title:"Evidence received",content:"Reviewing the three files."}],context:{history:[],documents:[]}
    })));
    const { container } = render(<App />);
    const picker = container.querySelector('input[type="file"]')!;
    for (const [choice, filename] of [["Image", "bill.png"], ["PDF document", "report.pdf"], ["Image", "quote.jpg"]]) {
      fireEvent.click(screen.getByRole("button", { name: "Add case input" }));
      fireEvent.click(screen.getByRole("button", { name: new RegExp(choice) }));
      fireEvent.change(picker, { target: { files: [new File(["fixture"], filename)] } });
      expect(screen.getByRole("button", { name: "Remove " + filename })).toBeVisible();
    }
    fireEvent.change(screen.getByRole("textbox", { name: "Coverage question" }), { target: { value: "Who pays first?" } });
    fireEvent.click(screen.getByRole("button", { name: "Analyze selected files" }));
    await screen.findByText("Evidence received");
    const body = vi.mocked(fetch).mock.calls[0][1]?.body as FormData;
    expect(body.get("user_query")).toBe("Who pays first?");
    expect((body.getAll("files")[1] as File).name).toBe("report.pdf");
  });

  it("retains the question and sends the structured selection with case history", async () => {
    const context = {history:[{user:{message:"Dental visit"}}], documents:[]};
    const components = [
      {type:"text",title:"Dental visit",content:"| Plan | Payment |\n|---|---|\n| Maple | Pending |"},
      {type:"multiple_choice",title:"Which plans paid?",options:["Maple","Elm"],allow_custom:true}];
    vi.mocked(fetch).mockResolvedValueOnce(new Response(JSON.stringify({components,context,planner:"Local Ollama"})))
      .mockResolvedValueOnce(new Response(JSON.stringify({components:[{type:"unrecognized"}],context})));
    render(<App/>);
    fireEvent.change(screen.getByLabelText("Coverage question"),{target:{value:"My dental visit"}});
    fireEvent.click(screen.getByLabelText("Analyze selected files"));
    await screen.findByRole("table");
    fireEvent.click(screen.getByLabelText("Maple"));
    fireEvent.click(screen.getByText("Submit answer"));
    await screen.findByText(/could not be displayed/);
    const body=vi.mocked(fetch).mock.calls[1][1]?.body as FormData;
    expect(JSON.parse(String(body.get("interaction"))).values).toEqual(["Maple"]);
    expect(JSON.parse(String(body.get("context")))).toEqual(context);
    expect(screen.getByLabelText("Maple")).toBeDisabled();
  });
});
