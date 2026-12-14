import type { NumberFormatContext } from "../locales";

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function formatNumber(
  value: number,
  context: NumberFormatContext,
  options: Intl.NumberFormatOptions,
): string {
  const fullOptions: Intl.NumberFormatOptions = {
    ...options,
    useGrouping: context.useGrouping,
  };
  try {
    return new Intl.NumberFormat(context.tag, fullOptions).format(value);
  } catch {
    return new Intl.NumberFormat("en", fullOptions).format(value);
  }
}

export function formatWatts(
  value: number | null | undefined,
  context: NumberFormatContext,
): string {
  if (!isFiniteNumber(value)) return "—";
  const formatted = formatNumber(Math.round(value), context, { maximumFractionDigits: 0 });
  return `${formatted} W`;
}

export function formatKilowatts(
  value: number | null | undefined,
  context: NumberFormatContext,
): string {
  if (!isFiniteNumber(value)) return "—";
  const formatted = formatNumber(value / 1000, context, {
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
