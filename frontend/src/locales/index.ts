import { en } from "./en";
import { fr, type Locale } from "./fr";

export type { Locale };
export const LOCALES = { en, fr } as const;
export type Language = keyof typeof LOCALES;

export function resolveLanguage(locale: string | undefined): Language {
  return locale && locale.toLowerCase().startsWith("fr") ? "fr" : "en";
}

export function getLocale(locale: string | undefined): Locale {
  return LOCALES[resolveLanguage(locale)];
}

export function translate(template: string, params: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_match, key: string) =>
    key in params ? String(params[key]) : `{${key}}`,
  );
}
