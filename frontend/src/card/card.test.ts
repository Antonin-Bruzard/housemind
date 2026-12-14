import { describe, expect, it } from "vitest";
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
    preempted_by: null,
    ...overrides,
  };
}

function nominalAttributes(): Record<string, unknown> {
  return {
    consumers: [
      consumer({ key: "room_a", name: "Room A", priority: 1, reserved_w: 900 }),
      consumer({ key: "device_1", name: "Device 1", priority: 10, reserved_w: 1200 }),
      consumer({
        key: "room_b",
        name: "Room B",
        priority: 20,
        reserved_w: 700,
        reason: "insufficient_power",
        granted: false,
      }),
      consumer({
        key: "device_3",
        name: "Device 3",
        priority: 45,
        granted: false,
        reason: "insufficient_power",
        reserved_w: 2000,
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
  options: { locale?: string; lastUpdated?: string } = {},
): HomeAssistant {
  return {
    locale: options.locale ?? "fr-FR",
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

describe("HousemindEnergyCard", () => {
  it("registers the card and exposes a stub config", () => {
    expect(customElements.get("housemind-energy-card")).toBe(HousemindEnergyCard);
    expect(getStubConfig()).toEqual({ entity: ENTITY_ID });
    expect(window.customCards?.some((card) => card.type === CARD_TYPE)).toBe(true);
  });

  it("renders the nominal state in French", async () => {
    const card = await render();
    const content = text(card);
    expect(content).toContain("Énergie");
    expect(content).toMatch(/il y a [345] s/);
    expect(content).toContain("Accordé");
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
    expect(content).toContain("Puissance insuffisante");
    expect(content).toContain("Room B a coupé Device 3");
    expect(content).not.toMatch(/\d{1,2}:\d{2}/);
    expect(card.shadowRoot?.querySelectorAll(".rail-segment")).toHaveLength(2);
    expect(card.shadowRoot?.querySelector(".rail-free")).not.toBeNull();
  });

  it("uses English when hass.locale is not French", async () => {
    const card = await render(undefined, makeHass(nominalAttributes(), { locale: "en-US" }));
    const content = text(card);
    expect(content).toContain("Energy");
    expect(content).toContain("Granted");
    expect(content).toContain("of 3.4 kW available");
    expect(content).toContain("Grid");
  });

  it("renders the narrow layout with short labels, hidden power and a show more control", async () => {
    const attributes = nominalAttributes();
    attributes.consumers = Array.from({ length: 5 }, (_, index) =>
      consumer({
        key: `device_${index + 1}`,
        name: `Device ${index + 1}`,
        priority: (index + 1) * 10,
      }),
    );
    const card = await render(undefined, makeHass(attributes));
    (card as unknown as { narrow: boolean }).narrow = true;
    await card.updateComplete;
    const content = text(card);
    expect(content).toContain("Sol.");
    expect(content).toContain("Bat.");
    expect(content).toContain("Rés.");
    expect(content).toContain("Device 3");
    expect(content).not.toContain("Device 4");
    expect(content).toContain("+ 2 autres consommateurs");
    expect(card.shadowRoot?.querySelector(".consumer-power")).toBeNull();
    const button = card.shadowRoot?.querySelector(".more-button") as HTMLButtonElement;
    button.click();
    await card.updateComplete;
    expect(text(card)).toContain("Device 5");
  });

  it("renders the preemption banner when preempted_by is set", async () => {
    const card = await render();
    const banners = card.shadowRoot?.querySelectorAll(".banner");
    expect(banners).toHaveLength(1);
    expect(text(card)).toContain("Room B a coupé Device 3 : libère 2 000 W".replace(/\s/g, " "));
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
    expect(content).toContain("5 min");
    expect(content).toContain("indisponible");
    expect(content).toContain("1,9 kW");
    expect(content).toContain("72 %");
    expect(card.shadowRoot?.querySelectorAll(".source-row.unavailable")).toHaveLength(1);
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
    const missing = await render(undefined, { locale: "fr-FR", states: {} });
    expect(text(missing)).toContain("Entité du plan énergie introuvable.");
  });

  it("keeps injected markup as plain text (S8)", async () => {
    const attributes = nominalAttributes();
    attributes.consumers = [
      consumer({
        key: "evil",
        name: "<img src=x onerror=alert(1)>",
        reason: "invalid_demand",
        granted: false,
      }),
    ];
    const card = await render(undefined, makeHass(attributes));
    expect(card.shadowRoot?.querySelector("img")).toBeNull();
    expect(text(card)).toContain("<img src=x onerror=alert(1)>");
  });
});
