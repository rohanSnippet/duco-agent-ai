import { inr, safePercent } from "./format";
import type { PaymentBreakdown } from "./types";

export default function CostFlow({ claim }: { claim: PaymentBreakdown }) {
  const parts = [
    { label: "Primary", value: claim.primary_payment, tint: "#3178cb" },
    { label: "Secondary", value: claim.secondary_payment, tint: "#41ad92" },
    { label: "Patient", value: claim.patient_share, tint: "#f0a84a" },
  ];
  const scale = (value: string) => Math.max(Number(value) ? 4 : 0, safePercent(value, claim.allowed) * 4.5);
  let y = 76;
  return (
    <div className="flow-wrap" aria-label={`Cost flow for ${claim.description}`}>
      <svg className="flow-svg" viewBox="0 0 700 270" role="img" aria-label={`${inr(claim.billed)} split between payers and patient`}>
        <text x="28" y="30" className="flow-heading">Billed / allowed</text>
        <rect x="28" y="55" width="175" height="190" rx="18" className="flow-bill" />
        <text x="48" y="101" className="flow-caption">TOTAL BILL</text>
        <text x="48" y="138" className="flow-total">{inr(claim.billed)}</text>
        <text x="48" y="171" className="flow-caption">100% reconciled</text>
        <path d="M203 150 C280 150 275 86 356 86" className="flow-link primary-link" />
        <path d="M203 150 C280 150 275 151 356 151" className="flow-link secondary-link" />
        <path d="M203 150 C280 150 275 216 356 216" className="flow-link patient-link" />
        {parts.map((part, index) => {
          const top = y + index * 65;
          const width = scale(part.value);
          return (
            <g key={part.label}>
              <rect x="356" y={top} width={width} height="14" rx="7" fill={part.tint} opacity=".35" />
              <rect x="366" y={top - 22} width="304" height="49" rx="12" className="flow-row" />
              <circle cx="386" cy={top + 2} r="6" fill={part.tint} />
              <text x="402" y={top - 3} className="flow-caption">{part.label} · Plan {part.label === "Primary" ? claim.primary_plan : part.label === "Secondary" ? claim.secondary_plan : "member"}</text>
              <text x="402" y={top + 16} className="flow-value">{inr(part.value)}</text>
            </g>
          );
        })}
      </svg>
      <div className="flow-equation" aria-label="Payment totals">
        <span>{inr(claim.primary_payment)}</span><b>+</b><span>{inr(claim.secondary_payment)}</span><b>+</b><span>{inr(claim.patient_share)}</span><b>=</b><strong>{inr(claim.allowed)}</strong>
      </div>
    </div>
  );
}
