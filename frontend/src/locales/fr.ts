import type { en } from "./en";

export const fr: typeof en = {
  card: {
    title: "Énergie",
    granted_label: "Accordé",
    available_suffix: "sur {power} disponibles",
    freshness_seconds: "il y a {seconds} s",
    freshness_unavailable: "heure de mise à jour inconnue",
    consumers_title: "Consommateurs",
    empty: "Aucun consommateur configuré.",
    entity_missing: "Entité du plan énergie introuvable.",
    more_consumers: "+ {count} autres consommateurs",
    unavailable: "indisponible",
    sensor_chip: "Capteurs indisponibles",
    suspended_title: "Répartition suspendue",
    suspended_body:
      "Un ou plusieurs capteurs ne répondent plus. Les appareils passent à l'arrêt de sécurité après {delay}.",
    preemption_banner: "{preempter} a coupé {consumer} : libère {power}",
    unknown_reason: "Inconnu",
    sources: {
      solar: "Solaire",
      load: "Consommation totale",
      grid: "Réseau",
      battery: "Batterie",
      solar_short: "Sol.",
      load_short: "Conso.",
      grid_short: "Rés.",
      battery_short: "Bat.",
    },
    reason: {
      ok: "Accordé",
      no_demand: "Pas de demande",
      insufficient_power: "Puissance insuffisante",
      min_on: "Marche min.",
      min_off: "Arrêt min.",
      preempted: "Préempté",
      sensors_unavailable: "Capteurs indisponibles",
      grid_limit: "Limite réseau",
      stale_demand: "Demande périmée",
      invalid_demand: "Demande invalide",
    },
  },
  card_name: "House Mind Énergie",
  card_description: "Répartition de la puissance en temps réel entre consommateurs",
};
export type Locale = typeof fr;
