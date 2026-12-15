export const REASON_COLORS: Record<string, string> = {
  ok: "ok",
  no_demand: "muted",
  insufficient_power: "danger",
  min_on: "info",
  min_off: "info",
  preempted: "warn",
  sensors_unavailable: "danger",
  grid_limit: "danger",
  stale_demand: "warn",
  invalid_demand: "danger",
};

export function reasonColorClass(reason: string | undefined): string {
  if (!reason) return "muted";
  return REASON_COLORS[reason] ?? "muted";
}
