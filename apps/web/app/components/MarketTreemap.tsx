"use client";

import { TreemapChart } from "echarts/charts";
import { TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import type { EChartsCoreOption } from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { useEffect, useMemo, useRef, useState } from "react";

echarts.use([TreemapChart, TooltipComponent, CanvasRenderer]);

export type MarketHeatmapStock = {
  ts_code: string;
  name: string;
  close: string;
  pct_change: string;
  amount: string;
  circulating_market_value: string;
};

export type MarketHeatmapIndustry = {
  name: string;
  stock_count: number;
  amount: string;
  circulating_market_value: string;
  stocks: MarketHeatmapStock[];
};

export type MarketHeatmapState = {
  status: "ok";
  trade_date: string;
  latest_price_date: string;
  latest_size_date: string;
  latest_inputs_aligned: boolean;
  classification: "security_master.current_industry";
  stock_count: number;
  industry_count: number;
  unclassified_stock_count: number;
  price_sources: string[];
  size_sources: string[];
  industries: MarketHeatmapIndustry[];
};

export type MarketTreemapSelection = {
  ts_code: string;
  name: string;
  industry: string;
};

type AreaMode = "amount" | "circulating_market_value";

type HeatmapNode = {
  name: string;
  value: number;
  pctChange: number;
  itemStyle: { color: string };
  children?: HeatmapNode[];
  nodeType: "industry" | "stock";
  code?: string;
  close?: number;
  amount: number;
  marketValue: number;
  stockCount?: number;
  industry?: string;
};

function compactMoney(value: number): string {
  if (value >= 1e12) return `${(value / 1e12).toFixed(2)}万亿`;
  if (value >= 1e8) return `${(value / 1e8).toFixed(2)}亿`;
  if (value >= 1e4) return `${(value / 1e4).toFixed(2)}万`;
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(value);
}

function quote(value: number): string {
  return new Intl.NumberFormat("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function signedPercent(value: number | undefined): string {
  if (value === undefined || !Number.isFinite(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

function changeColor(value: number): string {
  if (value >= 7) return "#c8333d";
  if (value >= 3) return "#dc4650";
  if (value >= 1) return "#e65b63";
  if (value > 0.1) return "#bd6068";
  if (value <= -7) return "#08724d";
  if (value <= -3) return "#11855d";
  if (value <= -1) return "#23976c";
  if (value < -0.1) return "#3b8e70";
  return "#3a4b60";
}

function areaValue(stock: MarketHeatmapStock, mode: AreaMode): number {
  return Number(stock[mode]);
}

function buildTree(data: MarketHeatmapState, mode: AreaMode): HeatmapNode[] {
  return data.industries.flatMap((industry) => {
    const stocks = industry.stocks
      .map((stock) => {
        const value = areaValue(stock, mode);
        return {
          name: stock.name,
          value,
          pctChange: Number(stock.pct_change),
          itemStyle: { color: changeColor(Number(stock.pct_change)) },
          nodeType: "stock" as const,
          code: stock.ts_code,
          close: Number(stock.close),
          amount: Number(stock.amount),
          marketValue: Number(stock.circulating_market_value),
          industry: industry.name,
        };
      })
      .filter((stock) => Number.isFinite(stock.value) && stock.value > 0);
    if (stocks.length === 0) return [];
    const value = stocks.reduce((sum, stock) => sum + stock.value, 0);
    const pctChange = stocks.reduce(
      (sum, stock) => sum + stock.pctChange * stock.value / value,
      0,
    );
    return [
      {
        name: industry.name,
        value,
        pctChange,
        itemStyle: { color: changeColor(pctChange) },
        children: stocks,
        nodeType: "industry" as const,
        amount: Number(industry.amount),
        marketValue: Number(industry.circulating_market_value),
        stockCount: stocks.length,
      },
    ];
  });
}

export function MarketTreemap({
  data,
  onSelectStock,
}: {
  data: MarketHeatmapState | undefined;
  onSelectStock?: (selection: MarketTreemapSelection) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [areaMode, setAreaMode] = useState<AreaMode>("amount");
  const tree = useMemo(() => (data ? buildTree(data, areaMode) : []), [areaMode, data]);
  const visibleStocks = useMemo(
    () => tree.reduce((sum, industry) => sum + (industry.stockCount ?? 0), 0),
    [tree],
  );

  useEffect(() => {
    if (!container.current || !data || tree.length === 0) return;
    const chart = echarts.init(container.current, undefined, { renderer: "canvas" });
    const render = () => {
      const rootStyle = getComputedStyle(document.documentElement);
      const text = rootStyle.getPropertyValue("--text-strong").trim();
      const muted = rootStyle.getPropertyValue("--muted").trim();
      const border = rootStyle.getPropertyValue("--bg").trim();
      const panel = rootStyle.getPropertyValue("--panel-solid").trim();
      const uiFont = rootStyle.getPropertyValue("--font-ui").trim();
      const chartWidth = container.current?.clientWidth ?? 1200;
      const industryLabelFontSize = chartWidth >= 1700 ? 15 : chartWidth >= 1280 ? 14 : 12;
      const stockLabelFontSize = chartWidth >= 1700 ? 13 : chartWidth >= 1280 ? 12 : 11;
      const option: EChartsCoreOption = {
        animationDurationUpdate: 360,
        tooltip: {
          trigger: "item",
          renderMode: "richText",
          backgroundColor: panel,
          borderColor: rootStyle.getPropertyValue("--border-strong").trim(),
          padding: [11, 14],
          textStyle: {
            color: text,
            fontFamily: uiFont,
            fontSize: 13,
            fontWeight: 600,
            lineHeight: 21,
          },
          formatter: (params: { data?: HeatmapNode; name?: string }) => {
            const node = params.data;
            if (
              !node ||
              (node.nodeType !== "industry" && node.nodeType !== "stock")
            ) {
              return params.name ?? "市场热力图";
            }
            if (node.nodeType === "industry") {
              return [
                node.name,
                `行业加权涨跌  ${signedPercent(node.pctChange)}`,
                `成分数量  ${node.stockCount ?? 0}`,
                `成交额  ${compactMoney(node.amount)}`,
                `流通市值  ${compactMoney(node.marketValue)}`,
              ].join("\n");
            }
            return [
              `${node.name}  ${node.code ?? ""}`,
              `最新价  ${node.close === undefined ? "—" : quote(node.close)}`,
              `涨跌幅  ${signedPercent(node.pctChange)}`,
              `成交额  ${compactMoney(node.amount)}`,
              `流通市值  ${compactMoney(node.marketValue)}`,
            ].join("\n");
          },
        },
        series: [
          {
            type: "treemap",
            data: tree,
            roam: false,
            nodeClick: "zoomToNode",
            leafDepth: 1,
            squareRatio: 1.15,
            visibleMin: 8,
            breadcrumb: {
              show: true,
              height: 30,
              bottom: 0,
              itemStyle: { color: panel, borderColor: border },
              textStyle: {
                color: muted,
                fontFamily: uiFont,
                fontSize: 12,
                fontWeight: 650,
              },
            },
            label: {
              show: true,
              color: "#f7f9fc",
              fontFamily: uiFont,
              fontSize: stockLabelFontSize,
              fontWeight: 750,
              lineHeight: stockLabelFontSize + 5,
              overflow: "truncate",
              ellipsis: "…",
              textBorderColor: "rgba(3, 12, 22, 0.42)",
              textBorderWidth: 2,
              formatter: "{b}",
            },
            upperLabel: {
              show: true,
              height: 30,
              color: "#f7f9fc",
              fontFamily: uiFont,
              fontSize: industryLabelFontSize,
              fontWeight: 800,
              lineHeight: industryLabelFontSize + 6,
              overflow: "truncate",
              ellipsis: "…",
              textBorderColor: "rgba(3, 12, 22, 0.42)",
              textBorderWidth: 2,
            },
            itemStyle: {
              borderColor: border,
              borderWidth: 1,
              gapWidth: 1,
            },
            levels: [
              {
                itemStyle: { borderWidth: 0, gapWidth: 2 },
              },
              {
                label: {
                  show: true,
                  fontSize: industryLabelFontSize,
                  fontWeight: 800,
                  lineHeight: industryLabelFontSize + 6,
                  padding: [3, 5],
                },
                upperLabel: {
                  show: true,
                  fontSize: industryLabelFontSize,
                  fontWeight: 800,
                },
                itemStyle: { borderColor: border, borderWidth: 2, gapWidth: 2 },
              },
              {
                label: {
                  show: true,
                  fontSize: stockLabelFontSize,
                  fontWeight: 750,
                  lineHeight: stockLabelFontSize + 5,
                  padding: [2, 4],
                },
                itemStyle: { borderColor: border, borderWidth: 1, gapWidth: 1 },
              },
            ],
          },
        ],
      };
      chart.setOption(option, true);
    };

    render();
    chart.on("click", (params) => {
      const node = params.data as HeatmapNode | undefined;
      if (node?.nodeType !== "stock" || !node.code) return;
      onSelectStock?.({
        ts_code: node.code,
        name: node.name,
        industry: node.industry ?? "未分类",
      });
    });
    const resizeObserver = new ResizeObserver(() => {
      chart.resize();
      render();
    });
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
  }, [data, onSelectStock, tree]);

  if (!data || tree.length === 0) {
    return (
      <div className="cockpit-data-empty heatmap-empty">
        等待权威日线、行业分类与流通市值数据
      </div>
    );
  }

  return (
    <div className="market-heatmap-workspace">
      <div className="market-heatmap-toolbar">
        <div>
          <span>DATA SCOPE</span>
          <strong>
            {data.industry_count}个行业 · {visibleStocks}只证券 · {data.trade_date}
          </strong>
          <em>当前行业快照 · 非历史时点行业</em>
          {!data.latest_inputs_aligned && (
            <em className="heatmap-alignment-warning">
              日线 {data.latest_price_date} · 每日指标 {data.latest_size_date} ·
              图表已统一回退至 {data.trade_date}
            </em>
          )}
        </div>
        <div className="heatmap-mode-switch" role="group" aria-label="热力图面积口径">
          <button
            type="button"
            className={areaMode === "amount" ? "active" : ""}
            aria-pressed={areaMode === "amount"}
            onClick={() => setAreaMode("amount")}
          >
            成交额
          </button>
          <button
            type="button"
            className={areaMode === "circulating_market_value" ? "active" : ""}
            aria-pressed={areaMode === "circulating_market_value"}
            onClick={() => setAreaMode("circulating_market_value")}
          >
            流通市值
          </button>
        </div>
      </div>
      <div
        className="market-treemap"
        ref={container}
        role="img"
        aria-label={`${data.trade_date}市场热力图，面积映射${
          areaMode === "amount" ? "成交额" : "流通市值"
        }，颜色映射涨跌幅，点击行业下钻，点击个股打开研究抽屉`}
      />
      <div className="market-heatmap-legend" aria-label="涨跌幅颜色图例">
        <span className="down-strong">≤ -7%</span>
        <span className="down">-3%</span>
        <span className="flat">0%</span>
        <span className="up">+3%</span>
        <span className="up-strong">≥ +7%</span>
        <em>绿跌 · 红涨 · 点击行业下钻 · 点击个股看证据 · 面包屑返回</em>
      </div>
    </div>
  );
}
