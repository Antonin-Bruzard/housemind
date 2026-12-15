import { HousemindEnergyCard } from "./housemind-energy-card";
import { en } from "../locales/en";

export { HousemindEnergyCard } from "./housemind-energy-card";
export type { CardConfig, HomeAssistant } from "../types";

export const CARD_TAG = "housemind-energy-card";
export const CARD_TYPE = "housemind-energy-card";

export function getStubConfig() {
  return HousemindEnergyCard.getStubConfig();
}

declare global {
  interface Window {
    customCards?: Array<{
      type: string;
      name: string;
      description: string;
      preview?: boolean;
    }>;
  }
}

if (typeof customElements !== "undefined" && !customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, HousemindEnergyCard);
}

if (typeof window !== "undefined") {
  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TYPE)) {
    window.customCards.push({
      type: CARD_TYPE,
      name: en.card_name,
      description: en.card_description,
      preview: false,
    });
  }
}
