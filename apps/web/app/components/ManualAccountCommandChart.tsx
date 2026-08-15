"use client";

import { GaugeChart } from "echarts/charts";
import { TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useRef } from "react";

echarts.use([GaugeChart, TooltipComponent, CanvasRenderer]);

function clampPercentage(value: number): number {
  return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0;
}

export function ManualAccountCommandChart({
  available,
  exposure,
  exposureLimit,
}: {
  available: boolean;
  exposure: number;
  exposureLimit: number;
}) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!container.current) return;

    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const root = getComputedStyle(document.documentElement);
      const strong = root.getPropertyValue("--text-strong").trim();
      const muted = root.getPropertyValue("--muted").trim();
      const border = root.getPropertyValue("--border").trim();
      const cyan = root.getPropertyValue("--cyan").trim();
      const warning = root.getPropertyValue("--warning").trim();
      const current = clampPercentage(exposure);
      const limit = clampPercentage(exposureLimit);

      const option: EChartsCoreOption = {
        animationDuration: 520,
        animationEasing: "cubicOut",
        tooltip: {
          trigger: "item",
          renderMode: "richText",
          backgroundColor: "rgba(5, 20, 36, .96)",
          borderColor: border,
          textStyle: { color: strong, fontSize: 12, lineHeight: 20 },
          formatter: (params: unknown) => {
            const item = params as { seriesName?: string; value?: number };
            return `${item.seriesName ?? "仓位"}<br/>${available ? Number(item.value ?? 0).toFixed(1) : "—"}%`;
          },
        },
        series: [
          {
            name: "总仓位上限",
            type: "gauge",
            center: ["50%", "54%"],
            radius: "89%",
            startAngle: 214,
            endAngle: -34,
            min: 0,
            max: 100,
            splitNumber: 4,
            progress: {
              show: true,
              width: 5,
              roundCap: true,
              itemStyle: { color: warning },
            },
            axisLine: { lineStyle: { width: 5, color: [[1, border]] } },
            axisTick: { show: false },
            splitLine: { show: false },
            axisLabel: { show: false },
            pointer: { show: false },
            anchor: { show: false },
            title: { show: false },
            detail: { show: false },
            data: [{ value: available ? limit : 0 }],
            silent: false,
          },
          {
            name: "当前权益仓位",
            type: "gauge",
            center: ["50%", "54%"],
            radius: "75%",
            startAngle: 214,
            endAngle: -34,
            min: 0,
            max: 100,
            progress: {
              show: true,
              width: 13,
              roundCap: true,
              itemStyle: {
                color: cyan,
                shadowBlur: 18,
                shadowColor: `${cyan}66`,
              },
            },
            axisLine: { lineStyle: { width: 13, color: [[1, border]] } },
            axisTick: { show: false },
            splitLine: { show: false },
            axisLabel: { show: false },
            pointer: { show: false },
            anchor: { show: false },
            title: {
              show: true,
              offsetCenter: [0, "32%"],
              color: muted,
              fontSize: 11,
              fontWeight: 600,
            },
            detail: {
              show: true,
              offsetCenter: [0, "-2%"],
              color: strong,
              fontSize: 30,
              fontWeight: 800,
              formatter: available ? "{value}%" : "—",
            },
            data: [{ value: available ? current : 0, name: "当前权益仓位" }],
            silent: false,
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
  }, [available, exposure, exposureLimit]);

  return (
    <div
      className="manual-account-allocation-chart"
      ref={container}
      role="img"
      aria-label={available
        ? `当前权益仓位${clampPercentage(exposure).toFixed(1)}%，总仓位上限${clampPercentage(exposureLimit).toFixed(1)}%`
        : "人工账户仓位读取中"}
    />
  );
}
