"use client";

import { BarChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([BarChart, GridComponent, TooltipComponent, CanvasRenderer]);

export type MarketKdjDistributionBin = {
  lower: number;
  upper: number;
  label: string;
  stock_count: number;
  share: string;
};

export type MarketKdjBreadthState = {
  calculation_status: "ready" | "partial" | "unavailable";
  indicator_version: "kdj-9-3-3-v1";
  value_axis: "K";
  minimum_observations: number;
  eligible_stock_count: number;
  calculated_stock_count: number;
  coverage: string;
  median_k: string | null;
  oversold_count: number;
  oversold_share: string;
  overbought_count: number;
  overbought_share: string;
  bins: MarketKdjDistributionBin[];
};

export type MarketBollingerIndustryItem = {
  name: string;
  eligible_stock_count: number;
  calculated_stock_count: number;
  coverage: string;
  available: boolean;
  median_bandwidth: string | null;
  median_bandwidth_percentile: string | null;
  compression_share: string | null;
  expansion_share: string | null;
  median_bandwidth_change_5d: string | null;
};

export type MarketTechnicalBreadthState = {
  status: "ok";
  trade_date: string;
  calculation_version: "market-technical-breadth-v1.0";
  universe: "listed_stock_with_valid_close";
  classification: "security_master.current_industry";
  price_sources: string[];
  kdj: MarketKdjBreadthState;
  bollinger_calculation_status: "ready" | "partial" | "unavailable";
  bollinger_indicator_version: "bollinger-20-2-252pct-v1";
  bollinger_minimum_history: number;
  industries: MarketBollingerIndustryItem[];
};

function percent(value: string | null | undefined, digits = 1): string {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? `${(parsed * 100).toFixed(digits)}%` : "—";
}

function industryColor(percentile: string | null, available: boolean): string {
  if (!available || percentile === null) return "rgba(83, 103, 126, 0.14)";
  const value = Math.max(0, Math.min(1, Number(percentile)));
  return `rgba(46, 126, 220, ${0.14 + value * 0.72})`;
}

function KdjDistributionChart({ data }: { data: MarketKdjBreadthState }) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current || data.calculation_status === "unavailable") return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const strong = root.getPropertyValue("--text-strong").trim();
      const faint = root.getPropertyValue("--faint").trim();
      const border = root.getPropertyValue("--border").trim();
      const panel = root.getPropertyValue("--panel-solid").trim();
      const option: EChartsCoreOption = {
        animationDuration: 300,
        grid: { left: 42, right: 12, top: 18, bottom: 32 },
        tooltip: {
          trigger: "axis",
          renderMode: "richText",
          backgroundColor: panel,
          borderColor: border,
          textStyle: { color: strong, fontSize: 12, lineHeight: 20 },
          formatter: (params: unknown) => {
            const first = (params as Array<{ dataIndex: number }>)[0];
            const item = data.bins[first.dataIndex];
            return `K值 ${item.label}<br/>证券 ${item.stock_count} 只<br/>占有效样本 ${percent(item.share)}`;
          },
        },
        xAxis: {
          type: "category",
          data: data.bins.map((item) => item.label),
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: { color: faint, fontSize: 10 },
        },
        yAxis: {
          type: "value",
          minInterval: 1,
          axisLabel: { color: faint, fontSize: 10 },
          splitLine: { lineStyle: { color: border, type: "dashed" } },
        },
        series: [
          {
            name: "证券数量",
            type: "bar",
            barMaxWidth: 38,
            data: data.bins.map((item) => ({
              value: item.stock_count,
              itemStyle: {
                color:
                  item.upper <= 20
                    ? "#2fc29b"
                    : item.lower >= 80
                      ? "#e4a63b"
                      : "#347bd1",
              },
            })),
          },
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
  }, [data]);

  if (data.calculation_status === "unavailable") {
    return (
      <div className="technical-breadth-empty">
        KDJ有效覆盖不足80%，不渲染可能误导的市场分布。
      </div>
    );
  }
  return (
    <div
      className="kdj-distribution-chart"
      ref={container}
      role="img"
      aria-label="全市场KDJ的K值分布直方图"
    />
  );
}

export function MarketTechnicalBreadth({
  data,
  unavailable,
}: {
  data?: MarketTechnicalBreadthState;
  unavailable: boolean;
}) {
  if (!data) {
    return (
      <div className="cockpit-data-empty technical-breadth-loading">
        {unavailable ? "技术广度权威数据暂不可用" : "正在计算KDJ广度与行业波动压缩"}
      </div>
    );
  }

  const availableIndustries = data.industries.filter((item) => item.available);
  return (
    <section className="market-technical-breadth" aria-label="市场技术广度与波动压缩">
      <header className="technical-breadth-authority">
        <div>
          <span>TECHNICAL BREADTH</span>
          <strong>{data.trade_date}</strong>
          <em>{data.calculation_version}</em>
        </div>
        <p>
          日线、复权因子与市场热力图同日对齐 · 来源 {data.price_sources.join(" / ") || "—"} ·
          当前行业分类仅用于最新横截面
        </p>
      </header>

      <div className="technical-breadth-grid">
        <article className="kdj-breadth-panel">
          <div className="technical-section-heading">
            <div>
              <span>KDJ MARKET BREADTH</span>
              <strong>全市场 K 值分布</strong>
            </div>
            <em>KDJ(9,3,3) · 最少{data.kdj.minimum_observations}个观测</em>
          </div>
          <div className="technical-kpi-strip">
            <div className="oversold">
              <span>K＜20 超卖集中</span>
              <strong>{percent(data.kdj.oversold_share)}</strong>
              <em>{data.kdj.oversold_count}只</em>
            </div>
            <div>
              <span>K值中位数</span>
              <strong>{data.kdj.median_k ?? "—"}</strong>
              <em>{data.kdj.indicator_version}</em>
            </div>
            <div className="overbought">
              <span>K＞80 过热集中</span>
              <strong>{percent(data.kdj.overbought_share)}</strong>
              <em>{data.kdj.overbought_count}只</em>
            </div>
            <div>
              <span>有效覆盖</span>
              <strong>{percent(data.kdj.coverage)}</strong>
              <em>{data.kdj.calculated_stock_count}/{data.kdj.eligible_stock_count}只</em>
            </div>
          </div>
          <KdjDistributionChart data={data.kdj} />
          <p className="technical-method-note">
            低位集中仅表示情绪偏冷，高位集中表示拥挤风险上升；不是买卖信号，也不代表后续方向。
          </p>
        </article>

        <article className="bollinger-compression-panel">
          <div className="technical-section-heading">
            <div>
              <span>VOLATILITY COMPRESSION</span>
              <strong>行业布林带宽度热力图</strong>
            </div>
            <em>BOLL(20,2) · 252日分位</em>
          </div>
          <div className="compression-legend" aria-label="布林带宽度分位图例">
            <span>浅 · 压缩</span>
            <i />
            <b />
            <strong>深 · 扩张</strong>
            <em>{availableIndustries.length}/{data.industries.length}行业通过门禁</em>
          </div>
          {data.bollinger_calculation_status === "unavailable" ? (
            <div className="technical-breadth-empty">
              行业样本覆盖不足80%，不渲染波动压缩热力图。
            </div>
          ) : (
            <div className="industry-compression-grid">
              {data.industries.map((industry) => {
                const expanding = Number(industry.median_bandwidth_change_5d) > 0;
                return (
                  <div
                    className={industry.available ? "" : "unavailable"}
                    style={{
                      backgroundColor: industryColor(
                        industry.median_bandwidth_percentile,
                        industry.available,
                      ),
                    }}
                    title={`${industry.name} · 带宽分位 ${percent(industry.median_bandwidth_percentile)} · 压缩占比 ${percent(industry.compression_share)} · 覆盖 ${percent(industry.coverage)}`}
                    key={industry.name}
                  >
                    <strong>{industry.name}</strong>
                    <span>{percent(industry.median_bandwidth_percentile)}</span>
                    <em className={expanding ? "expanding" : "compressing"}>
                      {industry.available
                        ? `${expanding ? "扩张" : "压缩"} · ${percent(industry.compression_share)}`
                        : "样本不足"}
                    </em>
                  </div>
                );
              })}
            </div>
          )}
          <p className="technical-method-note">
            浅色代表行业内个股带宽分位较低，是波动压缩观察区；压缩不等于即将上涨，方向需结合价格与成交证据。
          </p>
        </article>
      </div>
    </section>
  );
}
