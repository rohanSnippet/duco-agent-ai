export function inr(value: string | number): string {
  const number = Number(value);
  return `₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(number)}`;
}

export function safePercent(part: string, total: string): number {
  const denominator = Number(total);
  if (!denominator) return 0;
  return Math.max(0, Math.min(100, (Number(part) / denominator) * 100));
}
