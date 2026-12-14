import { LitElement, css, html, nothing, type TemplateResult } from "lit";
import {
  fillTemplate,
  formatDelay,
  formatKilowatts,
  formatWatts,
  freshnessSeconds,
  isFiniteNumber,
} from "./format";
import {
  getLocale,
  resolveLanguage,
  resolveNumberFormat,
  type Locale,
  type NumberFormatContext,
} from "../locales";
import { reasonColorClass } from "./reasons";
import type {
  CardConfig,
  ConsumerPlan,
  EnergyPlanAttributes,
  EnergySources,
  HomeAssistant,
  SourceCode,
} from "../types";

const DEFAULT_ENTITY = "sensor.housemind_energy_plan";
const NARROW_BREAKPOINT = 380;
const NARROW_CONSUMER_LIMIT = 3;
const FRESHNESS_INTERVAL_MS = 5000;

interface CleanConsumer {
  name: string;
  priority: string;
  granted: boolean;
  reason: string;
  reservedW: number;
  powerW: number | null;
  flexibility: string;
  preemptedBy: string | null;
}

function cleanConsumers(raw: unknown): CleanConsumer[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((entry): entry is ConsumerPlan => typeof entry === "object" && entry !== null)
    .map((entry) => ({
      name: typeof entry.name === "string" && entry.name.length > 0 ? entry.name : "—",
      priority: isFiniteNumber(entry.priority) ? String(Math.round(entry.priority)) : "—",
      granted: entry.granted === true,
      reason: typeof entry.reason === "string" ? entry.reason : "",
      reservedW: isFiniteNumber(entry.reserved_w) ? entry.reserved_w : 0,
      powerW: isFiniteNumber(entry.power_w) ? entry.power_w : null,
      flexibility: typeof entry.flexibility === "string" ? entry.flexibility : "",
      preemptedBy:
        typeof entry.preempted_by === "string" && entry.preempted_by.length > 0
          ? entry.preempted_by
          : null,
    }));
}

function reasonLabel(t: Locale, reason: string): string {
  const map = t.card.reason as Record<string, string>;
  return map[reason] ?? t.card.unknown_reason;
}

function consumerPower(consumer: CleanConsumer): number {
  if (consumer.granted) return consumer.reservedW;
  return consumer.powerW ?? 0;
}

export class HousemindEnergyCard extends LitElement {
  static override properties = {
    hass: { attribute: false },
    narrow: { state: true },
    expanded: { state: true },
  };

  static override styles = css`
    :host {
      display: block;
      --hm-solar: #f59e0b;
      --hm-battery: #34d399;
      --hm-grid: #38bdf8;
      --hm-danger: #e5484d;
      --hm-warn: #f59e0b;
      --hm-ok: #22c55e;
      --hm-rail-a: #f97316;
      --hm-rail-b: #8b5cf6;
    }

    .dark {
      --hm-rail-a: #fb923c;
      --hm-rail-b: #a78bfa;
    }

    ha-card {
      display: block;
      background: var(--card-background-color, #ffffff);
      color: var(--primary-text-color, #1f2933);
      border-radius: var(--ha-card-border-radius, 14px);
      padding: 16px 18px 14px;
      box-shadow: var(
        --ha-card-box-shadow,
        0 1px 3px rgba(0, 0, 0, 0.08),
        0 1px 2px rgba(0, 0, 0, 0.06)
      );
    }

    .header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 10px;
    }

    .title {
      font-size: 16px;
      font-weight: 600;
      color: var(--primary-text-color);
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .freshness {
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      color: var(--secondary-text-color);
      white-space: nowrap;
    }

    .dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      flex: 0 0 auto;
      background: var(--hm-ok);
    }

    .freshness.stale .dot {
      background: var(--hm-danger);
    }

    .chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 11px;
      font-weight: 600;
      padding: 2px 9px;
      border-radius: 999px;
      white-space: nowrap;
    }

    .chip.sensor-chip {
      background: rgba(229, 72, 77, 0.15);
      color: var(--hm-danger);
    }

    .chip.sensor-chip .dot {
      background: var(--hm-danger);
    }

    .balance-label {
      font-size: 12px;
      color: var(--secondary-text-color);
      margin-bottom: 2px;
    }

    .balance {
      display: flex;
      align-items: baseline;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }

    .balance-value {
      font-size: 32px;
      font-weight: 700;
      line-height: 1.05;
      color: var(--primary-text-color);
      white-space: nowrap;
    }

    .balance-available {
      font-size: 13px;
      color: var(--secondary-text-color);
    }

    .narrow .balance-value {
      font-size: 28px;
    }

    .rail {
      display: flex;
      gap: 4px;
      height: 28px;
      margin-bottom: 12px;
      align-items: stretch;
    }

    .rail-segment {
      border-radius: 6px;
      min-width: 2px;
      transition: width 0.3s ease;
    }

    .rail-segment.rail-a {
      background: var(--hm-rail-a);
    }

    .rail-segment.rail-b {
      background: var(--hm-rail-b);
    }

    .rail-free {
      border-radius: 6px;
      border: 1px dashed var(--divider-color, rgba(127, 127, 127, 0.45));
      box-sizing: border-box;
    }

    .sources {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 8px 14px;
      margin-bottom: 14px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.18));
    }

    .sources.narrow {
      gap: 8px 10px;
    }

    .source-inline {
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      color: var(--secondary-text-color);
      min-width: 0;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .source-inline .source-value {
      color: var(--primary-text-color);
      font-weight: 600;
    }

    .source-dot {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      flex: 0 0 auto;
    }

    .source-dot.solar {
      background: var(--hm-solar);
    }

    .source-dot.battery {
      background: var(--hm-battery);
    }

    .source-dot.grid {
      background: var(--hm-grid);
    }

    .source-dot.load {
      background: var(--primary-color, #6366f1);
    }

    .source-dot.available {
      background: var(--hm-ok);
    }

    .source-dot.unavailable {
      background: var(--hm-danger);
    }

    .consumers {
      display: flex;
      flex-direction: column;
      gap: 6px;
    }

    .consumer {
      display: grid;
      grid-template-columns: 28px minmax(0, 1fr) auto auto;
      align-items: center;
      gap: 10px;
      padding: 8px 10px;
      border-radius: 10px;
      background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
      border: 1px solid transparent;
    }

    .consumer.granted {
      border-color: rgba(249, 115, 22, 0.35);
    }

    .narrow .consumer {
      grid-template-columns: 28px minmax(0, 1fr) auto;
      padding: 7px 8px;
    }

    .priority {
      width: 26px;
      height: 26px;
      border-radius: 8px;
      display: grid;
      place-items: center;
      font-size: 12px;
      font-weight: 700;
      background: var(--divider-color, rgba(127, 127, 127, 0.2));
      color: var(--secondary-text-color);
    }

    .consumer.granted .priority {
      background: rgba(249, 115, 22, 0.18);
      color: #ea580c;
    }

    .consumer-name {
      font-size: 14px;
      font-weight: 550;
      color: var(--primary-text-color);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .consumer-power {
      font-size: 13px;
      font-weight: 600;
      color: var(--primary-text-color);
      white-space: nowrap;
      text-align: right;
    }

    .reason-chip {
      font-size: 11px;
      font-weight: 600;
      padding: 2px 8px;
      border-radius: 999px;
      white-space: nowrap;
    }

    .reason-chip.ok {
      background: rgba(34, 197, 94, 0.16);
      color: #16a34a;
    }

    .reason-chip.warn {
      background: rgba(245, 158, 11, 0.18);
      color: #d97706;
    }

    .reason-chip.danger {
      background: rgba(229, 72, 77, 0.16);
      color: var(--hm-danger);
    }

    .reason-chip.info {
      background: rgba(56, 189, 248, 0.16);
      color: #0284c7;
    }

    .reason-chip.muted {
      background: rgba(127, 127, 127, 0.16);
      color: var(--secondary-text-color);
    }

    .reason-chip.forced {
      background: rgba(249, 115, 22, 0.18);
      color: #ea580c;
    }

    .more-button {
      align-self: flex-start;
      margin-top: 2px;
      border: none;
      background: none;
      padding: 4px 2px;
      font-size: 13px;
      font-weight: 600;
      color: var(--primary-color, var(--accent-color, #2563eb));
      cursor: pointer;
    }

    .banner {
      margin-top: 10px;
      padding: 9px 12px;
      border-radius: 8px;
      font-size: 12px;
      background: rgba(245, 158, 11, 0.14);
      color: var(--primary-text-color);
      border: 1px solid rgba(245, 158, 11, 0.25);
    }

    .empty,
    .missing {
      font-size: 13px;
      color: var(--secondary-text-color);
      padding: 8px 2px;
    }

    .alert {
      padding: 12px 14px;
      border-radius: 10px;
      background: rgba(229, 72, 77, 0.12);
      margin-bottom: 12px;
    }

    .alert-title {
      font-size: 15px;
      font-weight: 700;
      color: var(--hm-danger);
      margin-bottom: 4px;
    }

    .alert-body {
      font-size: 12.5px;
      color: var(--primary-text-color);
      line-height: 1.4;
    }

    .source-rows {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }

    .source-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      font-size: 13px;
    }

    .source-row-label {
      display: flex;
      align-items: center;
      gap: 8px;
      color: var(--primary-text-color);
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .source-row-value {
      color: var(--secondary-text-color);
      font-weight: 600;
      white-space: nowrap;
    }

    .source-row.unavailable .source-row-value {
      color: var(--hm-danger);
    }
  `;

  hass?: HomeAssistant;
  narrow = false;
  expanded = false;

  private config: CardConfig = {};
  private observer?: ResizeObserver;
  private freshnessTimer?: number;

  static getStubConfig(): CardConfig {
    return { entity: DEFAULT_ENTITY };
  }

  setConfig(config: CardConfig | undefined): void {
    if (config !== undefined && (typeof config !== "object" || config === null)) {
      throw new Error("Invalid card configuration");
    }
    this.config = { ...(config ?? {}) };
    this.requestUpdate();
  }

  getCardSize(): number {
    return 6;
  }

  override connectedCallback(): void {
    super.connectedCallback();
    if (typeof ResizeObserver !== "undefined") {
      this.observer = new ResizeObserver((entries) => {
        const width = entries[0]?.contentRect.width ?? 0;
        this.narrow = width > 0 && width <= NARROW_BREAKPOINT;
      });
      this.observer.observe(this);
    }
    this.freshnessTimer = window.setInterval(() => {
      this.requestUpdate();
    }, FRESHNESS_INTERVAL_MS);
  }

  override disconnectedCallback(): void {
    this.observer?.disconnect();
    this.observer = undefined;
    if (this.freshnessTimer !== undefined) {
      window.clearInterval(this.freshnessTimer);
      this.freshnessTimer = undefined;
    }
    super.disconnectedCallback();
  }

  override render(): TemplateResult {
    const locale = this.hass?.locale;
    const fallbackLanguage = this.hass?.language;
    const t = getLocale(locale, fallbackLanguage);
    const language = resolveLanguage(locale, fallbackLanguage);
    const numberFormat = resolveNumberFormat(locale, fallbackLanguage);
    const entityId = this.config.entity || DEFAULT_ENTITY;
    const entity = this.hass?.states?.[entityId];

    if (this.hass && !entity) {
      return this.renderShell(html`<div class="missing">${t.card.entity_missing}</div>`);
    }
    if (!entity) {
      return this.renderShell(
        html`<div class="missing">${this.config.title ?? t.card.title}</div>`,
      );
    }

    const attrs = (entity.attributes ?? {}) as EnergyPlanAttributes;
    const consumers = cleanConsumers(attrs.consumers);
    const dark = this.hass?.themes?.darkMode === true;
    return attrs.budget_valid === false
      ? this.renderSensorsUnavailable(attrs, consumers, t, numberFormat, language, dark)
      : this.renderNominal(attrs, consumers, t, numberFormat, entity.last_updated, dark);
  }

  private renderShell(content: TemplateResult): TemplateResult {
    return html`<ha-card>${content}</ha-card>`;
  }

  private renderNominal(
    attrs: EnergyPlanAttributes,
    consumers: CleanConsumer[],
    t: Locale,
    numberFormat: NumberFormatContext,
    lastUpdated: string | undefined,
    dark: boolean,
  ): TemplateResult {
    const title = this.config.title ?? t.card.title;
    const sources: EnergySources =
      attrs.sources && typeof attrs.sources === "object" ? attrs.sources : {};
    const unavailable = new Set(
      Array.isArray(attrs.unavailable_sources) ? attrs.unavailable_sources : [],
    );
    const grantedTotal = isFiniteNumber(attrs.granted_w)
      ? attrs.granted_w
      : consumers
          .filter((consumer) => consumer.granted)
          .reduce((sum, consumer) => sum + consumer.reservedW, 0);
    const available = isFiniteNumber(attrs.available_w) ? attrs.available_w : null;
    const scale = Math.max(available ?? 0, grantedTotal, 1);
    const freeWidth = available === null ? 0 : Math.max(available - grantedTotal, 0) / scale;
    const grantedConsumers = consumers.filter(
      (consumer) => consumer.granted && consumer.reservedW > 0,
    );
    const seconds = freshnessSeconds(lastUpdated, Date.now());
    const freshnessText =
      seconds === null
        ? t.card.freshness_unavailable
        : fillTemplate(t.card.freshness_seconds, { seconds });
    const stale =
      seconds !== null &&
      isFiniteNumber(attrs.safety_stop_after_s) &&
      seconds > attrs.safety_stop_after_s;

    const sourceCodes: SourceCode[] = ["solar", "battery", "grid"];
    const sourcesBlock = sourceCodes.map((code) => {
      const isUnavailable = unavailable.has(code);
      const label = this.narrow
        ? (t.card.sources as Record<string, string>)[`${code}_short`]
        : t.card.sources[code];
      return html`<div class="source-inline">
        <span class="source-dot ${code} ${isUnavailable ? "unavailable" : ""}"></span>
        <span>${label}</span>
        <span class="source-value"
          >${
            isUnavailable
              ? t.card.unavailable
              : formatKilowatts(sourcesValue(sources, code), numberFormat)
          }</span
        >
      </div>`;
    });

    const visibleConsumers =
      this.narrow && !this.expanded ? consumers.slice(0, NARROW_CONSUMER_LIMIT) : consumers;
    const hiddenCount = consumers.length - visibleConsumers.length;

    const consumerRows = visibleConsumers.map((consumer) => {
      const forced = consumer.granted && consumer.flexibility === "forced";
      const chipLabel = forced ? t.card.flexibility.forced : reasonLabel(t, consumer.reason);
      const color = forced ? "forced" : reasonColorClass(consumer.reason);
      return html`<div class="consumer ${consumer.granted ? "granted" : ""}">
        <span class="priority">${consumer.priority}</span>
        <span class="consumer-name">${consumer.name}</span>
        ${
          this.narrow
            ? nothing
            : html`<span class="consumer-power"
                >${formatWatts(consumerPower(consumer), numberFormat)}</span
              >`
        }
        <span class="reason-chip ${color}">${chipLabel}</span>
      </div>`;
    });

    const banners = consumers
      .filter((consumer) => consumer.preemptedBy !== null)
      .map((consumer) => {
        const base = fillTemplate(t.card.preemption_banner, {
          preempter: consumer.preemptedBy ?? "",
          consumer: consumer.name,
        });
        const freed = consumer.powerW !== null && consumer.powerW > 0;
        const suffix = freed
          ? fillTemplate(t.card.preemption_power_suffix, {
              power: formatWatts(consumer.powerW, numberFormat),
            })
          : "";
        return html`<div class="banner">${base}${suffix}</div>`;
      });

    return this.renderShell(html`
      <div class="${this.narrow ? "narrow " : ""}${dark ? "dark" : ""}">
        <div class="header">
          <span class="title">${title}</span>
          <span class="freshness ${stale ? "stale" : ""}">
            <span class="dot"></span>
            <span>${freshnessText}</span>
          </span>
        </div>

        <div class="balance-label">${t.card.granted_label}</div>
        <div class="balance">
          <span class="balance-value">${formatKilowatts(grantedTotal, numberFormat)}</span>
          <span class="balance-available"
            >${fillTemplate(t.card.available_suffix, {
              power: formatKilowatts(available, numberFormat),
            })}</span
          >
        </div>

        <div class="rail">
          ${grantedConsumers.map(
            (consumer, index) =>
              html`<span
                class="rail-segment ${index % 2 === 0 ? "rail-a" : "rail-b"}"
                style="width:${Math.min(100, (consumer.reservedW / scale) * 100)}%"
              ></span>`,
          )}
          ${
            freeWidth > 0
              ? html`<span class="rail-free" style="width:${freeWidth * 100}%"></span>`
              : nothing
          }
        </div>

        <div class="sources ${this.narrow ? "narrow" : ""}">${sourcesBlock}</div>

        <div class="consumers">
          ${consumerRows.length > 0 ? consumerRows : html`<div class="empty">${t.card.empty}</div>`}
          ${
            hiddenCount > 0
              ? html`<button
                  class="more-button"
                  type="button"
                  @click=${() => {
                    this.expanded = true;
                  }}
                >
                  ${fillTemplate(t.card.more_consumers, { count: hiddenCount })}
                </button>`
              : nothing
          }
        </div>

        ${banners}
      </div>
    `);
  }

  private renderSensorsUnavailable(
    attrs: EnergyPlanAttributes,
    _consumers: CleanConsumer[],
    t: Locale,
    numberFormat: NumberFormatContext,
    language: string,
    dark: boolean,
  ): TemplateResult {
    const title = this.config.title ?? t.card.title;
    const sources: EnergySources =
      attrs.sources && typeof attrs.sources === "object" ? attrs.sources : {};
    const unavailable = new Set(
      Array.isArray(attrs.unavailable_sources) ? attrs.unavailable_sources : [],
    );
    const sourceCodes: SourceCode[] = ["solar", "load", "battery", "grid"];
    const delay = formatDelay(attrs.safety_stop_after_s);

    const rows = sourceCodes.map((code) => {
      const isUnavailable = unavailable.has(code);
      const value = sourceValueLabel(code, sources, numberFormat, isUnavailable, t);
      return html`<div class="source-row ${isUnavailable ? "unavailable" : ""}">
        <span class="source-row-label">
          <span class="source-dot ${isUnavailable ? "unavailable" : "available"}"></span>
          <span>${t.card.sources[code]}</span>
        </span>
        <span class="source-row-value">${value}</span>
      </div>`;
    });

    const unavailableCodes = sourceCodes.filter((code) => unavailable.has(code));
    const sensorLabels = t.card.sensor_labels as Record<string, string>;
    const labels = unavailableCodes
      .map((code) => sensorLabels[code])
      .filter((label): label is string => Boolean(label));
    let body = fillTemplate(t.card.suspended_body, { delay });
    if (labels.length > 0) {
      const joined = labels.join(language === "fr" ? " et " : " and ");
      const sentence = fillTemplate(
        labels.length === 1 ? t.card.suspended_sensor_one : t.card.suspended_sensor_many,
        { sources: joined },
      );
      body = `${sentence} ${fillTemplate(t.card.suspended_safety, { delay })}`;
    }

    return this.renderShell(html`
      <div class="${this.narrow ? "narrow " : ""}${dark ? "dark" : ""}">
        <div class="header">
          <span class="title">${title}</span>
          <span class="chip sensor-chip"><span class="dot"></span>${t.card.sensor_chip}</span>
        </div>
        <div class="alert">
          <div class="alert-title">${t.card.suspended_title}</div>
          <div class="alert-body">${body}</div>
        </div>
        <div class="source-rows">${rows}</div>
      </div>
    `);
  }
}

function sourcesValue(sources: EnergySources, code: SourceCode): number | null {
  const map: Record<SourceCode, number | null | undefined> = {
    solar: sources.solar_w,
    load: sources.load_w,
    grid: sources.grid_w,
    battery: sources.battery_w,
  };
  const value = map[code];
  return isFiniteNumber(value) ? value : null;
}

function sourceValueLabel(
  code: SourceCode,
  sources: EnergySources,
  numberFormat: NumberFormatContext,
  unavailable: boolean,
  t: Locale,
): string {
  if (unavailable) return t.card.unavailable;
  if (code === "battery" && isFiniteNumber(sources.battery_soc)) {
    return `${Math.round(sources.battery_soc)} %`;
  }
  const value = sourcesValue(sources, code);
  return value === null ? "—" : formatKilowatts(value, numberFormat);
}
