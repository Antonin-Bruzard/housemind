export function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function formatWatts(value: number | null | undefined, locale: string): string {
  if (!isFiniteNumber(value)) return "—";
  const formatted = Math.round(value).toLocaleString(locale, {
    maximumFractionDigits: 0,
  });
  return `${formatted} W`;
}

export function formatKilowatts(value: number | null | undefined, locale: string): string {
  if (!isFiniteNumber(value)) return "—";
  const formatted = (value / 1000).toLocaleString(locale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
  return `${formatted} kW`;
}

export function formatDelay(seconds: number | null | undefined): string {
  if (!isFiniteNumber(seconds)) return "—";
  const whole = Math.max(0, Math.round(seconds));
  if (whole >= 60 && whole % 60 === 0) {
    return `${whole / 60} min`;
  }
  return `${whole} s`;
}

export function freshnessSeconds(lastUpdated: string | undefined, now: number): number | null {
  if (!lastUpdated) return null;
  const parsed = Date.parse(lastUpdated);
  if (Number.isNaN(parsed)) return null;
  return Math.max(0, Math.floor((now - parsed) / 1000));
}

export function fillTemplate(template: string, params: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (match, key: string) =>
    key in params ? String(params[key]) : match,
  );
}
