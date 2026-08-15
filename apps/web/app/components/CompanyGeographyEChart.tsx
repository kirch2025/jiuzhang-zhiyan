"use client";

import { MapChart } from "echarts/charts";
import {
  AriaComponent,
  TooltipComponent,
  VisualMapComponent,
} from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef } from "react";

import type { ApprovedProvinceMapAsset } from "./ApprovedProvinceMapAsset";
import type { CompanyGeographyRegion } from "./CompanyGeographyMap";

echarts.use([
  MapChart,
  AriaComponent,
  TooltipComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

type CompanyGeographyEChartProps = {
  asset: ApprovedProvinceMapAsset;
  regions: CompanyGeographyRegion[];
  selectedRegion: string;
  onSelectRegion: (region: string) => void;
  onSelectCity: (city: string) => void;
};

function numberText(value: number): string {
  return value.toLocaleString("zh-CN");
}

function mapLayout(viewportWidth: number) {
  if (viewportWidth >= 1200) {
    return {
      center: ["43%", "47%"],
      size: "112%",
      inset: { right: "3%", bottom: "6%", width: "11.5%", height: "18%" },
    };
  }
  if (viewportWidth >= 840) {
    return {
      center: ["43%", "47%"],
      size: "116%",
      inset: { right: "3%", bottom: "6%", width: "12.5%", height: "19%" },
    };
  }
  return {
    center: ["46%", "45%"],
    size: "68%",
    inset: { right: "3%", bottom: "7%", width: "14%", height: "19%" },
  };
}

const DENSE_REGION_LABELS = new Set(["北京", "天津", "上海", "香港", "澳门"]);
const COMPACT_REGION_LABELS = new Set([
  "内蒙古",
  "黑龙江",
  "新疆",
  "西藏",
  "青海",
  "四川",
  "云南",
  "广东",
  "海南",
  "台湾",
]);

export function CompanyGeographyEChart({
  asset,
  regions,
  selectedRegion,
  onSelectRegion,
  onSelectCity,
}: CompanyGeographyEChartProps) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.EChartsType | null>(null);
  const selectionRef = useRef(selectedRegion);
  const selectRegionRef = useRef(onSelectRegion);
  const selectCityRef = useRef(onSelectCity);
  const regionNames = useMemo(
    () => new Set(regions.map((region) => region.name)),
    [regions],
  );

  useEffect(() => {
    selectionRef.current = selectedRegion;
    selectRegionRef.current = onSelectRegion;
    selectCityRef.current = onSelectCity;
  }, [onSelectCity, onSelectRegion, selectedRegion]);

  useEffect(() => {
    const element = container.current;
    if (!element) return;

    echarts.registerMap(
      asset.manifest.map_name,
      asset.mapData as Parameters<typeof echarts.registerMap>[1],
    );
    const insetMapName = `${asset.manifest.map_name}-south-china-sea-inset`;
    if (asset.insetMapData) {
      echarts.registerMap(
        insetMapName,
        asset.insetMapData as unknown as Parameters<typeof echarts.registerMap>[1],
      );
    }
    const instance = echarts.init(element, undefined, { renderer: "canvas" });
    chart.current = instance;
    instance.on("click", (event) => {
      const name = event.name;
      if (typeof name !== "string" || !regionNames.has(name)) return;
      selectRegionRef.current(selectionRef.current === name ? "" : name);
      selectCityRef.current("");
    });

    let resizeFrame = 0;
    let lastWidth = 0;
    let lastHeight = 0;
    const resizeObserver = new ResizeObserver(([entry]) => {
      const width = Math.round(entry?.contentRect.width ?? 0);
      const height = Math.round(entry?.contentRect.height ?? 0);
      if (width <= 0 || height <= 0 || (width === lastWidth && height === lastHeight)) {
        return;
      }
      lastWidth = width;
      lastHeight = height;
      cancelAnimationFrame(resizeFrame);
      resizeFrame = requestAnimationFrame(() => {
        instance.resize({ width, height, silent: true });
        const layout = mapLayout(globalThis.innerWidth);
        instance.setOption({
          series: [
            {
              id: "company-geography-main-map",
              layoutCenter: layout.center,
              layoutSize: layout.size,
            },
            ...(asset.insetMapData
              ? [
                  {
                    id: "company-geography-island-inset",
                    ...layout.inset,
                  },
                ]
              : []),
          ],
        });
      });
    });
    resizeObserver.observe(element);
    return () => {
      cancelAnimationFrame(resizeFrame);
      resizeObserver.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, [asset, regionNames]);

  useEffect(() => {
    const instance = chart.current;
    const element = container.current;
    if (!instance || !element) return;
    const rootStyle = getComputedStyle(document.documentElement);
    const panel = rootStyle.getPropertyValue("--panel-solid").trim();
    const text = rootStyle.getPropertyValue("--text-strong").trim();
    const muted = rootStyle.getPropertyValue("--muted").trim();
    const faint = rootStyle.getPropertyValue("--faint").trim();
    const border = rootStyle.getPropertyValue("--border-strong").trim();
    const cyan = rootStyle.getPropertyValue("--cyan").trim();
    const uiFont = rootStyle.getPropertyValue("--font-ui").trim();
    const maximum = Math.max(1, ...regions.map((region) => region.company_count));
    const layout = mapLayout(globalThis.innerWidth);
    const compactLabels = globalThis.innerWidth < 840;
    const insetMapName = `${asset.manifest.map_name}-south-china-sea-inset`;
    const option: EChartsCoreOption = {
      animationDuration: 260,
      animationDurationUpdate: 180,
      aria: {
        enabled: true,
        decal: { show: false },
        description: "全国34个省级地区上市公司数量分布图，可通过下方键盘选择器操作。",
      },
      tooltip: {
        trigger: "item",
        renderMode: "richText",
        backgroundColor: panel,
        borderColor: border,
        padding: [9, 12],
        textStyle: { color: text, fontFamily: uiFont, fontSize: 12 },
        formatter: (event: { name?: string; value?: unknown }) => {
          const value = typeof event.value === "number" ? event.value : 0;
          return `${event.name ?? "省级地区"}\n上市公司  ${numberText(value)} 家`;
        },
      },
      visualMap: {
        show: false,
        seriesIndex: 0,
        min: 0,
        max: maximum,
        inRange: {
          color: [panel, "#123e52", "#12647a", cyan],
        },
      },
      series: [
        {
          id: "company-geography-main-map",
          type: "map",
          map: asset.manifest.map_name,
          roam: false,
          selectedMode: "single",
          layoutCenter: layout.center,
          layoutSize: layout.size,
          data: regions.map((region) => ({
            name: region.name,
            value: region.company_count,
            selected: selectedRegion === region.name,
          })),
          label: {
            show: true,
            color: muted,
            fontFamily: uiFont,
            fontSize: 9,
            formatter: (event: { name?: string }) => {
              const name = event.name ?? "";
              if (selectedRegion === name) return name;
              if (compactLabels && !COMPACT_REGION_LABELS.has(name)) return "";
              return DENSE_REGION_LABELS.has(name) ? "" : name;
            },
          },
          labelLayout: { hideOverlap: true },
          itemStyle: {
            areaColor: panel,
            borderColor: border,
            borderWidth: 0.8,
          },
          emphasis: {
            label: { color: text, fontWeight: 700 },
            itemStyle: { areaColor: "#1689a0", borderColor: cyan, borderWidth: 1.2 },
          },
          select: {
            label: { color: text, fontWeight: 700 },
            itemStyle: { areaColor: "#0f8ca4", borderColor: text, borderWidth: 1.4 },
          },
          silent: false,
          universalTransition: false,
          tooltip: { show: true },
        },
        ...(asset.insetMapData
          ? [
              {
                id: "company-geography-island-inset",
                type: "map" as const,
                map: insetMapName,
                roam: false,
                silent: true,
                selectedMode: false,
                right: layout.inset.right,
                bottom: layout.inset.bottom,
                width: layout.inset.width,
                height: layout.inset.height,
                label: { show: false },
                itemStyle: {
                  areaColor: "rgba(15, 140, 164, .08)",
                  borderColor: cyan,
                  borderWidth: 0.8,
                },
                emphasis: { disabled: true },
                tooltip: { show: false },
                z: 4,
              },
            ]
          : []),
      ],
      textStyle: { color: faint, fontFamily: uiFont },
    };
    instance.setOption(option, { notMerge: true });
  }, [asset, regions, selectedRegion]);

  return (
    <div
      className="company-geography-approved-map"
      role="img"
      aria-label="全国省级上市公司数量分布地图"
    >
      <div ref={container} className="company-geography-approved-map-canvas" />
      {asset.insetMapData && (
        <span className="company-geography-island-inset-label" aria-hidden="true">
          南海诸岛 · 示意
        </span>
      )}
    </div>
  );
}
