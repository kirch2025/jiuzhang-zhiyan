"use client";

import { LineChart } from "echarts/charts";
import {
  GridComponent,
  MarkAreaComponent,
  TooltipComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

import {
  MarketTreemap,
  type MarketHeatmapState,
  type MarketTreemapSelection,
} from "./MarketTreemap";

echarts.use([
  LineChart,
  GridComponent,
  MarkAreaComponent,
  TooltipComponent,
  CanvasRenderer,
]);

export type MarketRegimeComponent = {
  key: "breadth" | "median_return" | "limit_balance" | "activity" | "downside";
  label: string;
  score: string | null;
  weight: string;
  available: boolean;
  evidence: string;
};

export type MarketRegimeHistory = {
  trade_date: string;
  temperature_score: string | null;
  comparable_score: string;
  breadth_score: string;
  activity_score: string | null;
  median_pct_change: string;
  total_amount: string;
  advancers: number;
  decliners: number;
  flat: number;
};

export type MarketRegimeShadow = {
  tradeDate: string;
  capturedAt: string;
  temperatureScore: string | null;
  scoreCoverage: string;
  status: "ready" | "stale" | "unavailable";
  session: "preopen" | "open" | "lunch" | "closed";
};

export type MarketRegimeState = {
  status: "ok";
  trade_date: string;
  score_version: "market-temperature-v1.0" | "market-temperature-intraday-v1.0";
  calculation_status: "ready" | "partial" | "unavailable";
  temperature_score: string | null;
  temperature_label: string;
  universe: "point_in_time_listed_stock" | "authority_anchored_intraday_stock";
  stock_count: number;
  scored_stock_count: number;
  score_coverage: string;
  total_amount: string;
  amount_change_pct: string | null;
  amount_percentile: string | null;
  advancers: number;
  decliners: number;
  flat: number;
  advance_decline_ratio: string | null;
  breadth_balance: string;
  median_pct_change: string;
  limit_up_count: number | null;
  limit_down_count: number | null;
  limit_data_coverage: string;
  top10_amount_share: string;
  amount_hhi: string;
  downside_ratio: string;
  price_sources: string[];
  limit_sources: string[];
  components: MarketRegimeComponent[];
  history: MarketRegimeHistory[];
};

function signedPercent(value: string | null | undefined, digits = 2): string {
  if (value == null) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${number > 0 ? "+" : ""}${number.toFixed(digits)}%`;
}

function amountText(value: string | null | undefined): string {
  if (value == null) return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  if (number >= 1e12) return `${(number / 1e12).toFixed(2)}万亿`;
  if (number >= 1e8) return `${(number / 1e8).toFixed(2)}亿`;
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(number);
}

function percentage(value: string | null | undefined, digits = 1): string {
  if (value == null) return "—";
  const number = Number(value);
  return Number.isFinite(number) ? `${number.toFixed(digits)}%` : "—";
}

function ratioPercentage(value: string | null | undefined, digits = 1): string {
  if (value == null) return "—";
  const number = Number(value);
  return Number.isFinite(number) ? `${(number * 100).toFixed(digits)}%` : "—";
}

function temperatureClass(score: string | null | undefined): string {
  const value = Number(score);
  if (!Number.isFinite(value)) return "unknown";
  if (value < 40) return "cold";
  if (value <= 60) return "balanced";
  if (value <= 80) return "warm";
  return "hot";
}

function MarketRegimeTrend({
  history,
  shadow,
}: {
  history: MarketRegimeHistory[];
  shadow?: MarketRegimeShadow;
}) {
  const container = useRef<HTMLDivElement>(null);
  const activeShadow = Boolean(
    shadow
    && shadow.status === "ready"
    && ["open", "lunch"].includes(shadow.session),
  );

  useEffect(() => {
    if (!container.current || history.length < 2) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const strong = root.getPropertyValue("--text-strong").trim();
      const muted = root.getPropertyValue("--muted").trim();
      const faint = root.getPropertyValue("--faint").trim();
      const border = root.getPropertyValue("--border").trim();
      const panel = root.getPropertyValue("--panel-solid").trim();
      const accent = root.getPropertyValue("--accent").trim();
      // The newest history row can be a same-day placeholder whose full market
      // temperature is still unavailable.  It must not hide the final intraday
      // observation before a validated close score actually exists.
      const latestAuthorityIndex = history.findLastIndex((item) =>
        item.temperature_score !== null
        && Number.isFinite(Number(item.temperature_score)),
      );
      const latestAuthority = history[latestAuthorityIndex];
      const latestAuthorityDate = latestAuthority?.trade_date.slice(0, 10) ?? "";
      const shadowScore = Number(shadow?.temperatureScore);
      const latestComparable = Number(latestAuthority?.comparable_score);
      const showShadow = Boolean(
        shadow
        && shadow.status === "ready"
        && ["open", "lunch"].includes(shadow.session)
        && shadow.temperatureScore !== null
        && shadow.tradeDate.slice(0, 10) > latestAuthorityDate
        && Number.isFinite(shadowScore)
        && Number.isFinite(latestComparable),
      );
      const shadowTime = shadow
        ? new Date(shadow.capturedAt).toLocaleTimeString("zh-CN", {
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          })
        : "";
      const shadowCategory = shadow
        ? `${shadow.tradeDate.slice(5, 10)} ${shadowTime}`
        : "";
      const categories = [
        ...history.map((item) => item.trade_date.slice(5, 10)),
        ...(showShadow ? [shadowCategory] : []),
      ];
      const option: EChartsCoreOption = {
        animationDuration: 320,
        grid: { left: 40, right: 34, top: 42, bottom: 30 },
        tooltip: {
          trigger: "axis",
          renderMode: "richText",
          backgroundColor: panel,
          borderColor: border,
          textStyle: { color: strong, fontSize: 12, lineHeight: 19 },
        },
        xAxis: {
          type: "category",
          boundaryGap: false,
          data: categories,
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: {
            color: faint,
            fontSize: 10,
            hideOverlap: true,
          },
        },
        yAxis: {
          type: "value",
          min: 0,
          max: 100,
          interval: 25,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { lineStyle: { color: border, type: "dashed" } },
        },
        series: [
          {
            name: "收盘权威温度",
            type: "line",
            data: [
              ...history.map((item) =>
                item.temperature_score === null ? null : Number(item.temperature_score),
              ),
              ...(showShadow ? [null] : []),
            ],
            showSymbol: false,
            symbolSize: 6,
            connectNulls: false,
            smooth: 0.22,
            lineStyle: { color: accent, width: 2.4 },
            areaStyle: { color: `${accent}18` },
            markArea: {
              silent: true,
              data: [
                [{ yAxis: 0, itemStyle: { color: "rgba(34,165,117,.035)" } }, { yAxis: 40 }],
                [{ yAxis: 40, itemStyle: { color: "rgba(75,142,255,.025)" } }, { yAxis: 60 }],
                [{ yAxis: 60, itemStyle: { color: "rgba(228,166,59,.035)" } }, { yAxis: 80 }],
                [{ yAxis: 80, itemStyle: { color: "rgba(228,90,99,.045)" } }, { yAxis: 100 }],
              ],
            },
          },
          {
            name: "市场广度",
            type: "line",
            data: [
              ...history.map((item) => Number(item.breadth_score)),
              ...(showShadow ? [null] : []),
            ],
            showSymbol: false,
            symbolSize: 5,
            connectNulls: false,
            smooth: 0.18,
            lineStyle: { color: "#e4a63b", width: 1.5 },
          },
          {
            name: "成交活跃度",
            type: "line",
            data: [
              ...history.map((item) =>
                  item.activity_score === null ? null : Number(item.activity_score),
                ),
              ...(showShadow ? [null] : []),
            ],
            showSymbol: false,
            connectNulls: false,
            smooth: 0.18,
            lineStyle: { color: muted, width: 1.4, type: "dashed" },
          },
          ...(showShadow
            ? [
                {
                  name: "今日盘中参考",
                  type: "line",
                  data: [
                    ...Array(Math.max(0, history.length - 1)).fill(null),
                    latestComparable,
                    shadowScore,
                  ],
                  showSymbol: true,
                  symbolSize: 6,
                  connectNulls: false,
                  smooth: false,
                  lineStyle: { color: "#26c6b7", width: 2, type: "dashed" },
                  itemStyle: { color: "#26c6b7" },
                },
              ]
            : []),
        ],
      };
      chart.setOption(option, true);
    };
    render();
    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(container.current);
    const themeObserver = new MutationObserver(render);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => {
      resizeObserver.disconnect();
      themeObserver.disconnect();
      chart.dispose();
    };
  }, [history, shadow]);

  if (history.length === 0) {
    return (
      <div className="market-regime-trend-empty">
        <strong>等待市场状态历史</strong>
        <span>权威日频状态生成后再绘制历史曲线</span>
      </div>
    );
  }

  return (
    <div
      className="market-regime-trend-chart"
      ref={container}
      role="img"
      aria-label={activeShadow
        ? "最近60个交易日收盘权威市场状态与今日盘中参考趋势"
        : "最近60个交易日收盘权威市场状态趋势"}
    />
  );
}

export function MarketRegimeCenter({
  heatmap,
  regime,
  authorityRegime,
  shadow,
  unavailable,
  onSelectStock,
  mode = "close",
  snapshotMeta,
}: {
  heatmap?: MarketHeatmapState;
  regime?: MarketRegimeState;
  authorityRegime?: MarketRegimeState;
  shadow?: MarketRegimeShadow;
  unavailable: boolean;
  onSelectStock?: (selection: MarketTreemapSelection) => void;
  mode?: "close" | "intraday";
  snapshotMeta?: {
    capturedAt: string;
    authorityDate: string;
    coverage: string;
    minimumIndustryCoverage: string;
    skewMs: number;
    durationMs: number;
    status: "ready" | "stale" | "unavailable";
    session: "preopen" | "open" | "lunch" | "closed";
    decision: string;
  };
}) {
  if (!regime) {
    return (
      <div className="market-regime-center">
        <div className="cockpit-data-empty market-regime-empty">
          {unavailable
            ? "市场状态诊断权威数据暂不可用"
            : "正在计算市场温度、广度与成交活跃度"}
        </div>
      </div>
    );
  }

  const temperature = regime.temperature_score;
  const temperatureValue = Number(temperature);
  const gaugeValue = Number.isFinite(temperatureValue) ? temperatureValue : 0;
  const aligned = heatmap?.trade_date === regime.trade_date;
  const limitReady = regime.limit_up_count !== null && regime.limit_down_count !== null;
  const intraday = mode === "intraday";

  const kpis = [
    {
      label: "市场温度",
      value: temperature === null ? "—" : `${Number(temperature).toFixed(1)} / 100`,
      detail: `${regime.temperature_label} · ${intraday ? "盘中估算" : "收盘权威"}`,
      className: temperatureClass(temperature),
    },
    {
      label: "全市场成交额",
      value: amountText(regime.total_amount),
      detail: intraday
        ? "当日累计 · 同时刻历史活跃度尚未纳入"
        : `较前一交易日 ${signedPercent(regime.amount_change_pct, 1)} · 60日分位 ${percentage(regime.amount_percentile)}`,
    },
    {
      label: "上涨 / 下跌",
      value: `${regime.advancers} / ${regime.decliners}`,
      detail: `平盘 ${regime.flat} · 涨跌比 ${regime.advance_decline_ratio ? Number(regime.advance_decline_ratio).toFixed(2) : "—"}`,
    },
    {
      label: "涨跌幅中位数",
      value: signedPercent(regime.median_pct_change),
      detail: `横截面 ${regime.scored_stock_count}/${regime.stock_count} 只证券`,
      className: Number(regime.median_pct_change) > 0 ? "up" : Number(regime.median_pct_change) < 0 ? "down" : "",
    },
    {
      label: "涨停 / 跌停",
      value: limitReady ? `${regime.limit_up_count} / ${regime.limit_down_count}` : intraday ? "未纳入" : "暂不可计算",
      detail: intraday ? "等待当日权威上下限证据" : `涨跌停门禁覆盖 ${ratioPercentage(regime.limit_data_coverage)}`,
    },
  ];
  const authorityHistory = authorityRegime?.history ?? (intraday ? [] : regime.history);

  return (
    <div className="market-regime-center">
      <div className="market-regime-sourcebar" aria-label="市场横截面当前口径">
        <strong>{intraday ? "TDX盘中横截面" : "PostgreSQL收盘权威"}</strong>
        <p>
          {intraday && snapshotMeta
            ? `TDX分钟级快照 · ${new Date(snapshotMeta.capturedAt).toLocaleTimeString("zh-CN")} · 全市场覆盖 ${ratioPercentage(snapshotMeta.coverage)} · 批次时差 ${(snapshotMeta.skewMs / 1000).toFixed(1)}秒`
            : `日频权威 · 数据日 ${regime.trade_date} · 用于研究、回测与正式报告`}
        </p>
      </div>
      <div className="market-regime-authority">
        <span>{intraday ? "CAPTURED AT" : "DATA DATE"}</span>
        <strong>{intraday && snapshotMeta ? new Date(snapshotMeta.capturedAt).toLocaleString("zh-CN") : regime.trade_date}</strong>
        <span>SCORE MODEL</span>
        <strong>{regime.score_version}</strong>
        <span>COVERAGE</span>
        <strong>{ratioPercentage(regime.score_coverage)}</strong>
        <em>
          {intraday
            ? `颜色为盘中涨跌幅 · 面积可用当日累计成交额或${snapshotMeta?.authorityDate ?? "上一权威日"}流通市值`
            : `${aligned ? "热力图与诊断同一数据日" : "热力图与诊断日期未对齐"} · 当前上市状态按交易日过滤`}
        </em>
      </div>

      <div className="market-regime-kpis">
        {kpis.map((item) => (
          <article className={item.className ?? ""} key={item.label}>
            <span>{item.label}</span>
            <strong>{item.value}</strong>
            <em>{item.detail}</em>
          </article>
        ))}
      </div>

      <div className="market-regime-main">
        <section className="market-regime-visual" aria-label="行业与个股热力图">
          <MarketTreemap data={heatmap} onSelectStock={onSelectStock} />
        </section>

        <aside className="market-regime-diagnostics" aria-label="市场状态诊断">
          <div className={`market-temperature-card ${temperatureClass(temperature)}`}>
            <div className="temperature-gauge" role="img" aria-label={`市场温度${temperature ?? "不可用"}分`}>
              <svg viewBox="0 0 220 118" aria-hidden="true">
                <path className="gauge-track" d="M 20 102 A 90 90 0 0 1 200 102" pathLength="100" />
                <path
                  className="gauge-value"
                  d="M 20 102 A 90 90 0 0 1 200 102"
                  pathLength="100"
                  strokeDasharray={`${gaugeValue} 100`}
                />
              </svg>
              <div>
                <span>市场温度</span>
              <strong>{temperature === null ? "—" : Number(temperature).toFixed(1)}</strong>
                <em>{regime.temperature_label}</em>
              </div>
            </div>
            <p>
              {intraday
                ? "0–100盘中参考刻度，仅70%分项覆盖，不与收盘温度直接比较。"
                : "0–100历史状态刻度，仅描述当前市场截面，不代表方向预测。"}
            </p>
          </div>

          <div className="market-regime-components">
            {regime.components.map((component) => {
              const score = component.score === null ? 0 : Number(component.score);
              return (
                <article data-available={component.available} key={component.key}>
                  <div>
                    <strong>{component.label}</strong>
                    <span>权重 {Number(component.weight).toFixed(0)}%</span>
                  </div>
                  <div className="regime-component-track">
                    <i style={{ width: `${Math.max(0, Math.min(100, score))}%` }} />
                  </div>
                  <div>
                    <em>{component.available ? `${score.toFixed(1)}分` : "未纳入"}</em>
                    <small>{component.evidence}</small>
                  </div>
                </article>
              );
            })}
          </div>

          <div className="market-concentration-grid">
            <article>
              <span>前10成交集中度</span>
              <strong>{percentage(regime.top10_amount_share, 2)}</strong>
              <em>前10只证券成交额占比</em>
            </article>
            <article>
              <span>成交额 HHI</span>
              <strong>{Number(regime.amount_hhi).toFixed(2)}</strong>
              <em>0–10000集中度刻度</em>
            </article>
            <article>
              <span>显著下跌占比</span>
              <strong>{ratioPercentage(regime.downside_ratio, 2)}</strong>
              <em>当日跌幅不高于-5%</em>
            </article>
            <article>
              <span>计算状态</span>
              <strong>{regime.calculation_status === "ready" ? "完整" : regime.calculation_status === "partial" ? "部分" : "不可用"}</strong>
              <em>缺失分项不静默填补</em>
            </article>
          </div>
        </aside>
      </div>

      <section className="market-regime-history">
        <div className="market-regime-history-heading">
          <div>
            <span>{intraday && shadow ? "60 TRADING DAYS + INTRADAY REFERENCE" : "60 TRADING DAYS · AUTHORITY CLOSE"}</span>
            <strong>市场状态权威趋势</strong>
            <em>{intraday && shadow
              ? "蓝色实线为收盘权威 · 青色虚线为今日70%同口径参考 · 黄线为收盘市场广度"
              : "蓝色实线为收盘权威 · 黄线为收盘市场广度 · 当前未叠加盘中影子"}</em>
          </div>
        </div>
        <MarketRegimeTrend
          history={authorityHistory}
          shadow={shadow}
        />
      </section>

      <footer className="market-regime-methodology">
        <strong>{intraday ? "盘中参考口径：" : "V1.0 透明评分："}</strong>
        {intraday
          ? " 市场广度30% · 收益中位数25% · 下跌压力15%；涨跌停平衡和同时间成交活跃度暂未纳入，评分覆盖70%。只用于人工执行核验，不生成或提交交易指令。"
          : " 市场广度30% · 收益中位数25% · 涨跌停平衡15% · 成交活跃度15% · 下跌压力反向分15%。分项覆盖不足时自动剔除并披露评分覆盖率；受控AI仅可基于这些结构化证据生成解读。"}
      </footer>
    </div>
  );
}
