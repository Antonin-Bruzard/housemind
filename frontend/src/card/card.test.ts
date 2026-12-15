import { afterEach, describe, expect, it, vi } from "vitest";
import { HousemindEnergyCard, CARD_TYPE, getStubConfig } from "./index";
import type { CardConfig, HomeAssistant } from "../types";

const ENTITY_ID = "sensor.housemind_energy_plan";

function consumer(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    module: "devices",
    key: "device_1",
    name: "Device 1",
    priority: 10,
    granted: true,
    reason: "ok",
    reserved_w: 1200,
    power_w: 1200,
    flexibility: "preemptible",
    preempted_by: null,
    ...overrides,
  };
}

function nominalAttributes(): Record<string, unknown> {
  return {
    consumers: [
      consumer({
        key: "room_a",
        name: "Room A",
        priority: 1,
        reserved_w: 900,
        power_w: 900,
        flexibility: "forced",
      }),
      consumer({ key: "device_1", name: "Device 1", priority: 10, reserved_w: 1200 }),
      consumer({
        key: "room_b",
        name: "Room B",
        priority: 20,
        granted: false,
        reason: "insufficient_power",
        reserved_w: 0,
        power_w: 700,
      }),
      consumer({
        key: "device_3",
        name: "Device 3",
        priority: 45,
        granted: false,
        reason: "preempted",
        reserved_w: 0,
        power_w: 2000,
        preempted_by: "Room B",
      }),
    ],
    available_w: 3400,
    granted_w: 2100,
    budget_valid: true,
    budget_reason: null,
    sources: { solar_w: 5800, load_w: 1900, grid_w: 300, battery_w: -400, battery_soc: 72 },
    unavailable_sources: [],
    safety_stop_after_s: 300,
  };
}

function makeHass(
  attributes: unknown = nominalAttributes(),
  options: { locale?: unknown; language?: string; lastUpdated?: string } = {},
): HomeAssistant {
  return {
    locale: "locale" in options ? options.locale : { language: "fr" },
    language: options.language,
    states: {
      [ENTITY_ID]: {
        entity_id: ENTITY_ID,
        state: "2",
        last_updated: options.lastUpdated ?? new Date(Date.now() - 4000).toISOString(),
        attributes: attributes as Record<string, unknown>,
      },
    },
  };
}

async function render(
  config: CardConfig = { entity: ENTITY_ID },
  hass: HomeAssistant = makeHass(),
): Promise<HousemindEnergyCard> {
  const card = document.createElement("housemind-energy-card") as HousemindEnergyCard;
  card.setConfig(config);
  card.hass = hass;
  document.body.appendChild(card);
  await card.updateComplete;
  return card;
}

function text(card: HousemindEnergyCard): string {
  return (card.shadowRoot?.textContent ?? "").replace(/\s+/g, " ").trim();
}

afterEach(() => {
  document.body.replaceChildren();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("HousemindEnergyCard", () => {
  it("registers the card and exposes a stub config", () => {
    expect(customElements.get("housemind-energy-card")).toBe(HousemindEnergyCard);
    expect(getStubConfig()).toEqual({ entity: ENTITY_ID });
    expect(window.customCards?.some((card) => card.type === CARD_TYPE)).toBe(true);
  });

  it("renders the nominal state in French with an object locale", async () => {
    const card = await render(
      undefined,
      makeHass(nominalAttributes(), { locale: { language: "fr" } }),
    );
    const content = text(card);
    expect(content).toContain("Énergie");
    expect(content).toMatch(/il y a [345] s/);
    expect(content).toContain("Accordé");
    expect(content).toContain("Forcé");
    expect(content).toContain("Coupé");
    expect(content).toContain("2,1 kW");
    expect(content).toContain("sur 3,4 kW disponibles");
    expect(content).toContain("Solaire");
    expect(content).toContain("5,8 kW");
    expect(content).toContain("Batterie");
    expect(content).toContain("-0,4 kW");
    expect(content).toContain("Réseau");
    expect(content).toContain("0,3 kW");
    expect(content).toContain("Room A");
    expect(content).toContain("Device 1");
    expect(content).toContain("1 200 W");
    expect(content).toContain("2 000 W");
    expect(content).toContain("Puissance insuffisante");
    expect(content).toContain("Room B a coupé Device 3");
    expect(content).not.toMatch(/\d{1,2}:\d{2}/);
    expect(card.shadowRoot?.querySelectorAll(".rail-segment")).toHaveLength(2);
    const segments = card.shadowRoot?.querySelectorAll(".rail-segment") ?? [];
    expect(segments[0]?.classList.contains("rail-a")).toBe(true);
    expect(segments[1]?.classList.contains("rail-b")).toBe(true);
    expect(card.shadowRoot?.querySelector(".rail-free")).not.toBeNull();
    expect(card.shadowRoot?.querySelector(".reason-chip.forced")?.textContent).toContain("Forcé");
  });

  it("uses English with an object locale and falls back on string or missing locale", async () => {
    const card = await render(
      undefined,
      makeHass(nominalAttributes(), { locale: { language: "en" } }),
    );
    const content = text(card);
    expect(content).toContain("Energy");
    expect(content).toContain("Granted");
    expect(content).toContain("Forced");
    expect(content).toContain("Cut");
    expect(content).toContain("of 3.4 kW available");
    expect(content).toContain("Grid");

    const stringLocale = await render(undefined, makeHass(nominalAttributes(), { locale: "fr" }));
    expect(text(stringLocale)).toContain("Énergie");
    const unknownLocale = await render(undefined, makeHass(nominalAttributes(), { locale: 42 }));
    expect(text(unknownLocale)).toContain("Energy");
    const fallbackLanguage = await render(
      undefined,
      makeHass(nominalAttributes(), { locale: undefined, language: "fr" }),
    );
    expect(text(fallbackLanguage)).toContain("Énergie");
    const invalidTag = await render(
      undefined,
      makeHass(nominalAttributes(), { locale: { language: "bad_tag" } }),
    );
    expect(text(invalidTag)).toContain("2,000 W");
    expect(text(invalidTag)).toContain("2.1 kW");
  });

  it("applies dark rail variables from hass.themes.darkMode only", async () => {
    const lightCard = await render();
    expect(lightCard.shadowRoot?.querySelector(".dark")).toBeNull();
    const hass = makeHass();
    hass.themes = { darkMode: true };
    const darkCard = await render(undefined, hass);
    expect(darkCard.shadowRoot?.querySelector(".dark")).not.toBeNull();
    const styles = String(HousemindEnergyCard.styles);
    expect(styles).toContain(".dark");
    expect(styles).toContain("--hm-rail-a");
    expect(styles).toContain("--hm-rail-b");
    expect(styles).not.toContain("prefers-color-scheme");
  });

  it("renders the narrow layout at 380 px with short labels, hidden power and a show more control", async () => {
    let callback: ((entries: Array<{ contentRect: { width: number } }>) => void) | undefined;
    class FakeResizeObserver {
      constructor(handler: (entries: Array<{ contentRect: { width: number } }>) => void) {
        callback = handler;
      }
      observe(): void {}
      disconnect(): void {}
      unobserve(): void {}
    }
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = FakeResizeObserver as unknown as typeof ResizeObserver;
    try {
      const attributes = nominalAttributes();
      attributes.consumers = Array.from({ length: 5 }, (_, index) =>
        consumer({
          key: `device_${index + 1}`,
          name: `Device ${index + 1}`,
          priority: (index + 1) * 10,
        }),
      );
      const card = await render(undefined, makeHass(attributes));
      callback?.([{ contentRect: { width: 380 } }]);
      await card.updateComplete;
      const content = text(card);
      expect(content).toContain("Sol.");
      expect(content).toContain("Bat.");
      expect(content).toContain("Rés.");
      expect(content).toContain("Device 3");
      expect(content).not.toContain("Device 4");
      expect(content).toContain("+ 2 autres consommateurs ›");
      expect(card.shadowRoot?.querySelector(".consumer-power")).toBeNull();
      const button = card.shadowRoot?.querySelector(".more-button") as HTMLButtonElement;
      button.click();
      await card.updateComplete;
      expect(text(card)).toContain("Device 5");
      callback?.([{ contentRect: { width: 381 } }]);
      await card.updateComplete;
      expect((card as unknown as { narrow: boolean }).narrow).toBe(false);
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it("renders the preemption banner with power_w and omits it when absent or zero", async () => {
    const card = await render();
    const banners = card.shadowRoot?.querySelectorAll(".banner");
    expect(banners).toHaveLength(1);
    expect(text(card)).toContain("Room B a coupé Device 3 : libère 2 000 W".replace(/\s/g, " "));

    const withoutPower = nominalAttributes();
    withoutPower.consumers = [
      consumer({
        key: "device_3",
        name: "Device 3",
        granted: false,
        reason: "preempted",
        reserved_w: 0,
        power_w: 0,
        preempted_by: "Room B",
      }),
    ];
    const noPowerCard = await render(undefined, makeHass(withoutPower));
    expect(text(noPowerCard)).toContain("Room B a coupé Device 3");
    expect(text(noPowerCard)).not.toContain("libère");
    expect(noPowerCard.shadowRoot?.querySelector(".banner")).not.toBeNull();

    const missingPower = nominalAttributes();
    missingPower.consumers = [
      consumer({
        key: "device_3",
        name: "Device 3",
        granted: false,
        reason: "preempted",
        reserved_w: 0,
        power_w: undefined,
        preempted_by: "Room B",
      }),
    ];
    const missingCard = await render(undefined, makeHass(missingPower));
    expect(text(missingCard)).toContain("Room B a coupé Device 3");
    expect(text(missingCard)).not.toContain("libère");
  });

  it("renders the sensors unavailable state (C3)", async () => {
    const attributes = {
      ...nominalAttributes(),
      budget_valid: false,
      budget_reason: "sensors_unavailable",
      sources: { solar_w: null, load_w: 1900, grid_w: 0, battery_w: null, battery_soc: 72 },
      unavailable_sources: ["solar"],
      safety_stop_after_s: 300,
    };
    const card = await render(undefined, makeHass(attributes));
    const content = text(card);
    expect(content).toContain("Capteurs indisponibles");
    expect(content).toContain("Répartition suspendue");
    expect(content).toContain("Le capteur de production solaire ne répond plus.");
    expect(content).toContain("5 min");
    expect(content).toContain("indisponible");
    expect(content).toContain("1,9 kW");
    expect(content).toContain("72 %");
    expect(card.shadowRoot?.querySelectorAll(".source-row.unavailable")).toHaveLength(1);
    expect(card.shadowRoot?.querySelectorAll(".source-dot.available")).toHaveLength(3);
    expect(card.shadowRoot?.querySelectorAll(".source-dot.unavailable")).toHaveLength(1);
  });

  it("names multiple unavailable sources in the C3 message", async () => {
    const attributes = {
      ...nominalAttributes(),
      budget_valid: false,
      unavailable_sources: ["solar", "grid"],
      safety_stop_after_s: 120,
    };
    const card = await render(undefined, makeHass(attributes));
    const content = text(card);
    expect(content).toContain("Les capteurs de production solaire et du réseau ne répondent plus.");
    expect(content).toContain("2 min");
  });

  it("renders an empty plan without crashing", async () => {
    const attributes = {
      consumers: [],
      available_w: 0,
      granted_w: 0,
      budget_valid: true,
      budget_reason: null,
      sources: { solar_w: 0, load_w: 0, grid_w: 0, battery_w: 0, battery_soc: 0 },
      unavailable_sources: [],
      safety_stop_after_s: 300,
    };
    const card = await render(undefined, makeHass(attributes));
    expect(text(card)).toContain("Aucun consommateur configuré.");
    expect(card.shadowRoot?.querySelectorAll(".rail-segment")).toHaveLength(0);
  });

  it("survives missing attributes and missing entities", async () => {
    const card = await render(undefined, makeHass({}));
    expect(text(card)).toContain("Énergie");
    expect(text(card)).toContain("Aucun consommateur configuré.");
    const missing = await render(undefined, {
      locale: { language: "fr" },
      states: {},
    });
    expect(text(missing)).toContain("Entité du plan énergie introuvable.");
  });

  it("refreshes the freshness text every 5 s and clears the timer on removal", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T00:00:10.000Z"));
    const clearSpy = vi.spyOn(window, "clearInterval");
    const card = await render(
      undefined,
      makeHass(nominalAttributes(), { lastUpdated: "2026-01-01T00:00:06.000Z" }),
    );
    expect(text(card)).toContain("il y a 4 s");
    await vi.advanceTimersByTimeAsync(5000);
    await card.updateComplete;
    expect(text(card)).toContain("il y a 9 s");
    card.remove();
    expect(clearSpy).toHaveBeenCalled();
  });

  it("keeps injected markup as plain text (S8)", async () => {
    const attributes = nominalAttributes();
    attributes.consumers = [
      consumer({
        key: "evil",
        name: "<img src=x onerror=alert(1)>",
        reason: "preempted",
        granted: false,
        reserved_w: 0,
        power_w: 0,
        preempted_by: "<svg onload=alert(2)>",
      }),
    ];
    const card = await render(undefined, makeHass(attributes));
    expect(card.shadowRoot?.querySelector("img")).toBeNull();
    expect(card.shadowRoot?.querySelector("svg")).toBeNull();
    expect(text(card)).toContain("<img src=x onerror=alert(1)>");
    expect(text(card)).toContain("<svg onload=alert(2)>");
  });
});
