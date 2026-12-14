import { en } from "./en";
import { fr, type Locale } from "./fr";

export type { Locale };
export const LOCALES = { en, fr } as const;
export type Language = keyof typeof LOCALES;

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
