import { en } from "./en";
import { fr, type Locale } from "./fr";

export type { Locale };
export const LOCALES = { en, fr } as const;
export type Language = keyof typeof LOCALES;

export interface NumberFormatContext {
  tag: string;
  useGrouping: boolean;
}

function localeLanguage(locale: unknown): string | undefined {
  if (typeof locale === "string") return locale;
  if (locale && typeof locale === "object" && "language" in locale) {
    const language = (locale as { language?: unknown }).language;
    if (typeof language === "string") return language;
  }
  return undefined;
}

export function resolveLocaleTag(locale: unknown, fallbackLanguage?: unknown): string {
  const language = localeLanguage(locale);
  if (language) return language;
  if (typeof fallbackLanguage === "string" && fallbackLanguage.length > 0) {
    return fallbackLanguage;
  }
  return "en";
}

function localeNumberFormat(locale: unknown): unknown {
  if (locale && typeof locale === "object" && "number_format" in locale) {
    return (locale as { number_format?: unknown }).number_format;
  }
  return undefined;
}

export function resolveNumberFormat(
  locale: unknown,
  fallbackLanguage?: unknown,
): NumberFormatContext {
  const language = resolveLocaleTag(locale, fallbackLanguage);
  switch (localeNumberFormat(locale)) {
    case "comma_decimal":
      return { tag: "en-US", useGrouping: true };
    case "decimal_comma":
      return { tag: "de-DE", useGrouping: true };
    case "space_comma":
      return { tag: "fr-FR", useGrouping: true };
    case "none":
      return { tag: language, useGrouping: false };
    default:
      return { tag: language, useGrouping: true };
  }
}

export function resolveLanguage(locale: unknown, fallbackLanguage?: unknown): Language {
  const language = resolveLocaleTag(locale, fallbackLanguage);
  return language.toLowerCase().startsWith("fr") ? "fr" : "en";
}

export function getLocale(locale: unknown, fallbackLanguage?: unknown): Locale {
  return LOCALES[resolveLanguage(locale, fallbackLanguage)];
}

export function translate(template: string, params: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_match, key: string) =>
    key in params ? String(params[key]) : `{${key}}`,
  );
}
