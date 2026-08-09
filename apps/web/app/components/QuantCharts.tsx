"use client";

import { LineChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef } from "react";

echarts.use([LineChart, GridComponent, TooltipComponent, LegendComponent, CanvasRenderer]);

export type VerifiedSeries = {
  name: string;
  source: string;
  version: string;
  points: Array<{ timestamp: string; value: number }>;
};

type VerifiedTimeSeriesChartProps = {
  series: VerifiedSeries[];
  emptyTitle: string;
  emptyDescription: string;
};

function readCss(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function isVerified(series: VerifiedSeries[]) {
  return (
    series.length > 0 &&
    series.every(
      (item) =>
        item.name.trim() &&
        item.source.trim() &&
        item.version.trim() &&
        item.points.length > 0 &&
        item.points.every(
          (point) =>
            point.timestamp.trim() &&
            Number.isFinite(point.value),
        ),
    )
  );
}

export function VerifiedTimeSeriesChart({
  series,
  emptyTitle,
  emptyDescription,
}: VerifiedTimeSeriesChartProps) {
  const container = useRef<HTMLDivElement>(null);
  const verified = useMemo(() => isVerified(series), [series]);

  useEffect(() => {
    if (!container.current || !verified) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const accent = readCss("--accent");
      const up = readCss("--up");
      const muted = readCss("--muted");
      const faint = readCss("--faint");
      const border = readCss("--border");
      const colors = [up, accent, readCss("--cyan")];
      const timestamps = series[0]?.points.map((point) => point.timestamp) ?? [];
      const option: EChartsCoreOption = {
        animationDuration: 420,
        color: colors,
        grid: { left: 46, right: 18, top: 34, bottom: 30 },
        legend: {
          top: 0,
          left: 0,
          textStyle: { color: muted, fontSize: 10 },
        },
        tooltip: {
          trigger: "axis",
          backgroundColor: "rgba(5, 14, 24, .96)",
          borderColor: border,
          textStyle: { color: "#dce8f5", fontSize: 10 },
        },
        xAxis: {
          type: "category",
          data: timestamps,
          boundaryGap: false,
          axisLine: { lineStyle: { color: border } },
          axisTick: { show: false },
          axisLabel: { color: faint, fontSize: 9 },
        },
        yAxis: {
          type: "value",
          scale: true,
          axisLabel: { color: faint, fontSize: 9 },
          splitLine: { lineStyle: { color: border, type: "dashed" } },
        },
        series: series.map((item) => ({
          name: item.name,
          type: "line",
          data: item.points.map((point) => point.value),
          symbol: "none",
          smooth: 0.12,
          lineStyle: { width: 1.8 },
        })),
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
  }, [series, verified]);

  if (!verified) {
    return (
      <div className="verified-chart-empty">
        <div className="empty-grid" aria-hidden="true">
          <i />
          <i />
          <i />
          <i />
        </div>
        <span>VERIFIED SERIES REQUIRED</span>
        <h3>{emptyTitle}</h3>
        <p>{emptyDescription}</p>
        <div>
          <em>数据截止 —</em>
          <em>来源 —</em>
          <em>版本 —</em>
        </div>
      </div>
    );
  }

  return <div className="quant-chart verified-time-series" ref={container} />;
}
