export interface ConsumerPlan {
  module?: string;
  key?: string;
  name?: string;
  priority?: number;
  granted?: boolean;
  reason?: string;
  reserved_w?: number;
  power_w?: number | null;
  flexibility?: string | null;
  preempted_by?: string | null;
}

export interface EnergySources {
  solar_w?: number | null;
  load_w?: number | null;
  grid_w?: number | null;
  battery_w?: number | null;
  battery_soc?: number | null;
}

export interface EnergyPlanAttributes {
  consumers?: ConsumerPlan[];
  available_w?: number | null;
  granted_w?: number | null;
  budget_valid?: boolean;
  budget_reason?: string | null;
  sources?: EnergySources;
  unavailable_sources?: string[];
  safety_stop_after_s?: number | null;
}

export interface HassEntityState {
  entity_id?: string;
  state?: string;
  last_updated?: string;
  attributes?: EnergyPlanAttributes & Record<string, unknown>;
}

export interface HassLocale {
  language?: string;
  number_format?: string;
  [key: string]: unknown;
}

export interface HomeAssistant {
  locale?: HassLocale | string | unknown;
  language?: string;
  themes?: { darkMode?: boolean; [key: string]: unknown };
  states: Record<string, HassEntityState>;
}

export interface CardConfig {
  entity?: string;
  title?: string;
}

export type SourceCode = "solar" | "load" | "grid" | "battery";
