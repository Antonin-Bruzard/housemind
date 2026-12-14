import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { en } from "./en";
import { fr } from "./fr";
import { getLocale, resolveLanguage, resolveLocaleTag } from "./index";

function flatten(data: Record<string, unknown>, prefix = ""): Record<string, string> {
  const result: Record<string, string> = {};
  for (const [key, value] of Object.entries(data)) {
    const full = prefix ? `${prefix}.${key}` : key;
    if (typeof value === "object" && value !== null) {
      Object.assign(result, flatten(value as Record<string, unknown>, full));
    } else {
      result[full] = String(value);
    }
  }
  return result;
}

function contractReasons(): string[] {
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
  const source = readFileSync(
    resolve(root, "custom_components/housemind/core/contract.py"),
    "utf8",
  );
  const block = source.match(/class Reason\(StrEnum\):([\s\S]*?)\n(?:@dataclass|class )/);
  expect(block).not.toBeNull();
  const codes: string[] = [];
  for (const match of (block?.[1] ?? "").matchAll(/\w+\s*=\s*"([^"]+)"/g)) {
    codes.push(match[1]);
  }
  return codes;
}

describe("frontend locales", () => {
  it("has the same keys in English and French", () => {
    const enKeys = Object.keys(flatten(en)).sort();
    const frKeys = Object.keys(flatten(fr)).sort();
    expect(frKeys).toEqual(enKeys);
    expect(Object.values(flatten(en)).every((value) => value.length > 0)).toBe(true);
    expect(Object.values(flatten(fr)).every((value) => value.length > 0)).toBe(true);
  });

  it("translates every reason code from the contract", () => {
    const codes = contractReasons();
    expect(codes.length).toBeGreaterThanOrEqual(10);
    const enReasons = Object.fromEntries(
      Object.entries(flatten(en)).filter(([key]) => key.startsWith("card.reason.")),
    );
    const frReasons = Object.fromEntries(
      Object.entries(flatten(fr)).filter(([key]) => key.startsWith("card.reason.")),
    );
    for (const code of codes) {
      expect(enReasons[`card.reason.${code}`]).toBeTruthy();
      expect(frReasons[`card.reason.${code}`]).toBeTruthy();
    }
    expect(Object.keys(enReasons).sort()).toEqual(
      codes.map((code) => `card.reason.${code}`).sort(),
    );
  });

  it("resolves French locales and falls back to English", () => {
    expect(resolveLanguage("fr-FR")).toBe("fr");
    expect(resolveLanguage("en-GB")).toBe("en");
    expect(resolveLanguage(undefined)).toBe("en");
    expect(resolveLanguage({ language: "fr", number_format: "comma_decimal" })).toBe("fr");
    expect(resolveLanguage(42)).toBe("en");
    expect(resolveLanguage(undefined, "fr")).toBe("fr");
    expect(resolveLocaleTag({ language: "fr" }, "en")).toBe("fr");
    expect(resolveLocaleTag("en-GB", "fr")).toBe("en-GB");
    expect(getLocale("fr")).toBe(fr);
    expect(getLocale({ language: "de" })).toBe(en);
    expect(getLocale({ language: "fr" })).toBe(fr);
  });
});
