"use client";

import { useEffect, useMemo, useRef } from "react";
import { BarChart, LineChart } from "echarts/charts";
import { DataZoomComponent, GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([
  BarChart,
  LineChart,
  DataZoomComponent,
  GridComponent,
  TooltipComponent,
  CanvasRenderer,
]);

type QuintileItem = {
  quantile: 1 | 2 | 3 | 4 | 5;
  mean_forward_return: number | null;
};

type SeriesItem = {
  trade_date: string;
  rank_ic: number | null;
  rolling_60_rank_ic: number | null;
};

type DistributionBin = {
  label: string;
  observation_count: number;
  share: number;
};

function useChart(option: EChartsCoreOption) {
  const elementRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = elementRef.current;
    if (!element) return;
    const chart = echarts.init(element, undefined, { renderer: "canvas" });
    chart.setOption(option);
    const resizeObserver = new ResizeObserver(() => chart.resize());
    resizeObserver.observe(element);
    return () => {
      resizeObserver.disconnect();
      chart.dispose();
    };
  }, [option]);

  return elementRef;
}

function movingAverage(values: Array<number | null>, window: number) {
  return values.map((_, index) => {
    const slice = values
      .slice(Math.max(0, index - window + 1), index + 1)
      .filter((value): value is number => value !== null);
    if (slice.length < Math.min(window, index + 1)) return null;
    return slice.reduce((sum, value) => sum + value, 0) / slice.length;
  });
}

export function FactorQuintileChart({ items }: { items: QuintileItem[] }) {
  const option = useMemo<EChartsCoreOption>(
    () => ({
      animationDuration: 350,
      grid: { left: 64, right: 22, top: 18, bottom: 42 },
      tooltip: {
        trigger: "axis",
        valueFormatter: (value: unknown) =>
          typeof value === "number" ? `${(value * 100).toFixed(2)}%` : "—",
      },
      xAxis: {
        type: "category",
        data: items.map((item) => `Q${item.quantile}`),
        axisLabel: { color: "#91a9c3", fontSize: 12 },
        axisLine: { lineStyle: { color: "#27415c" } },
      },
      yAxis: {
        type: "value",
        axisLabel: {
          color: "#7890aa",
          formatter: (value: number) => `${(value * 100).toFixed(1)}%`,
        },
        splitLine: { lineStyle: { color: "rgba(64, 91, 119, .28)" } },
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 42,
          data: items.map((item) => ({
            value: item.mean_forward_return,
            itemStyle: {
              color:
                item.mean_forward_return === null
                  ? "#42566d"
                  : item.mean_forward_return >= 0
                    ? "#ed5b65"
                    : "#27b889",
            },
          })),
        },
      ],
    }),
    [items],
  );
  const ref = useChart(option);
  return <div ref={ref} className="factor-chart" aria-label="五分组平均未来收益图" />;
}

export function FactorRollingIcChart({ items }: { items: SeriesItem[] }) {
  const option = useMemo<EChartsCoreOption>(() => {
    const ordered = [...items].reverse();
    const rankIc = ordered.map((item) => item.rank_ic);
    return {
      animation: false,
      grid: { left: 58, right: 24, top: 24, bottom: 62 },
      tooltip: { trigger: "axis" },
      dataZoom: [
        { type: "inside", start: 75, end: 100 },
        {
          type: "slider",
          height: 18,
          bottom: 12,
          borderColor: "#27415c",
          backgroundColor: "#091727",
          fillerColor: "rgba(58, 134, 255, .18)",
          textStyle: { color: "#7890aa" },
        },
      ],
      xAxis: {
        type: "category",
        boundaryGap: false,
        data: ordered.map((item) => item.trade_date),
        axisLabel: { color: "#7890aa", hideOverlap: true },
        axisLine: { lineStyle: { color: "#27415c" } },
      },
      yAxis: {
        type: "value",
        scale: true,
        axisLabel: { color: "#7890aa" },
        splitLine: { lineStyle: { color: "rgba(64, 91, 119, .24)" } },
      },
      series: [
        {
          name: "日度RankIC",
          type: "line",
          symbol: "none",
          lineStyle: { width: 1, color: "rgba(122, 154, 188, .55)" },
          data: rankIc,
        },
        {
          name: "20日均线",
          type: "line",
          symbol: "none",
          lineStyle: { width: 2, color: "#35d3c6" },
          data: movingAverage(rankIc, 20),
        },
        {
          name: "60日滚动RankIC",
          type: "line",
          symbol: "none",
          lineStyle: { width: 2, color: "#f0ae48" },
          data: ordered.map((item) => item.rolling_60_rank_ic),
        },
      ],
    };
  }, [items]);
  const ref = useChart(option);
  return <div ref={ref} className="factor-chart factor-chart-wide" aria-label="滚动RankIC走势图" />;
}

export function FactorIcDistributionChart({ items }: { items: DistributionBin[] }) {
  const option = useMemo<EChartsCoreOption>(
    () => ({
      animationDuration: 350,
      grid: { left: 50, right: 16, top: 18, bottom: 58 },
      tooltip: {
        trigger: "axis",
        formatter: (parameters: unknown) => {
          const first = Array.isArray(parameters) ? parameters[0] : null;
          if (!first || typeof first !== "object") return "";
          const item = first as { dataIndex?: number };
          const selected = items[item.dataIndex ?? -1];
          return selected
            ? `${selected.label}<br/>样本 ${selected.observation_count.toLocaleString("zh-CN")}<br/>占比 ${(selected.share * 100).toFixed(1)}%`
            : "";
        },
      },
      xAxis: {
        type: "category",
        data: items.map((item) => item.label),
        axisLabel: { color: "#7890aa", rotate: 34, fontSize: 10 },
        axisLine: { lineStyle: { color: "#27415c" } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: "#7890aa" },
        splitLine: { lineStyle: { color: "rgba(64, 91, 119, .24)" } },
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 28,
          data: items.map((item, index) => ({
            value: item.observation_count,
            itemStyle: { color: index < 5 ? "#27a77e" : "#de5965" },
          })),
        },
      ],
    }),
    [items],
  );
  const ref = useChart(option);
  return <div ref={ref} className="factor-chart" aria-label="RankIC分布直方图" />;
}
