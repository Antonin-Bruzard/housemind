import { describe, expect, it } from "vitest";
import { formatKilowatts, formatWatts } from "./format";
import { resolveNumberFormat } from "../locales";

function normalize(value: string): string {
  return value.replace(/\s/g, " ");
}

describe("number formatting from hass.locale.number_format", () => {
  it("maps comma_decimal to en-US formatting", () => {
    const context = resolveNumberFormat({ language: "fr", number_format: "comma_decimal" });
    expect(context).toEqual({ tag: "en-US", useGrouping: true });
    expect(formatWatts(1200, context)).toBe("1,200 W");
    expect(formatKilowatts(2100, context)).toBe("2.1 kW");
  });

  it("maps decimal_comma to de-DE formatting", () => {
    const context = resolveNumberFormat({ language: "fr", number_format: "decimal_comma" });
    expect(context).toEqual({ tag: "de-DE", useGrouping: true });
    expect(formatWatts(1200, context)).toBe("1.200 W");
    expect(formatKilowatts(2100, context)).toBe("2,1 kW");
  });

  it("maps space_comma to fr-FR formatting", () => {
    const context = resolveNumberFormat({ language: "en", number_format: "space_comma" });
    expect(context).toEqual({ tag: "fr-FR", useGrouping: true });
    expect(normalize(formatWatts(1200, context))).toBe("1 200 W");
    expect(formatKilowatts(2100, context)).toBe("2,1 kW");
  });

  it("disables grouping for none while keeping the language", () => {
    const context = resolveNumberFormat({ language: "fr", number_format: "none" });
    expect(context).toEqual({ tag: "fr", useGrouping: false });
    expect(formatWatts(1200, context)).toBe("1200 W");
    expect(formatKilowatts(2100, context)).toBe("2,1 kW");
  });

  it.each(["language", "system", undefined])(
    "uses the language for number_format %s",
    (numberFormat) => {
      const context = resolveNumberFormat({ language: "fr", number_format: numberFormat });
      expect(context).toEqual({ tag: "fr", useGrouping: true });
      expect(normalize(formatWatts(1200, context))).toBe("1 200 W");
      expect(formatKilowatts(2100, context)).toBe("2,1 kW");
    },
  );

  it("uses the fallback language when locale is missing", () => {
    const context = resolveNumberFormat(undefined, "fr");
    expect(context).toEqual({ tag: "fr", useGrouping: true });
    expect(normalize(formatWatts(1200, context))).toBe("1 200 W");
  });

  it("falls back to English when the Intl tag is invalid", () => {
    const context = resolveNumberFormat({ language: "bad_tag" });
    expect(context.tag).toBe("bad_tag");
    expect(formatWatts(1200, context)).toBe("1,200 W");
    expect(formatKilowatts(2100, context)).toBe("2.1 kW");
  });
});
