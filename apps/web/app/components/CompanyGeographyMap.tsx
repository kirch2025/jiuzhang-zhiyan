"use client";

import { lazy, Suspense, useEffect, useState } from "react";

import {
  loadApprovedProvinceMapAsset,
  ProvinceMapAssetError,
  type ApprovedProvinceMapAsset,
} from "./ApprovedProvinceMapAsset";

const CompanyGeographyEChart = lazy(() =>
  import("./CompanyGeographyEChart").then((module) => ({
    default: module.CompanyGeographyEChart,
  })),
);

export type CompanyGeographyCity = {
  name: string;
  company_count: number;
  security_codes: string[];
};

export type CompanyGeographyRegion = {
  code: string;
  name: string;
  full_name: string;
  company_count: number;
  city_count: number;
  cities: CompanyGeographyCity[];
};

export type CompanyGeographyState = {
  status: "ok";
  calculation_version: "company-geography-v1.0";
  universe: "currently_listed_a_share";
  classification: "security_company_profile_snapshot.latest_valid";
  availability_scope: "current_reference_snapshot";
  observed_on: string | null;
  oldest_observed_on: string | null;
  universe_count: number;
  classified_count: number;
  mapped_count: number;
  unclassified_count: number;
  coverage_ratio: string;
  mapped_coverage_ratio: string;
  region_count: number;
  city_count: number;
  sources: string[];
  regions: CompanyGeographyRegion[];
  other_locations: Array<{ name: string; company_count: number }>;
  evidence_boundary: string;
};

type CompanyGeographyMapProps = {
  data?: CompanyGeographyState;
  unavailable?: boolean;
  selectedRegion: string;
  selectedCity: string;
  onSelectRegion: (region: string) => void;
  onSelectCity: (city: string) => void;
};

type ProvinceMapState =
  | { status: "checking" }
  | { status: "ready"; asset: ApprovedProvinceMapAsset }
  | { status: "fallback"; reason: string };

const REGION_TILE_LAYOUT: Record<string, { column: number; row: number }> = {
  新疆: { column: 1, row: 2 },
  西藏: { column: 2, row: 4 },
  青海: { column: 4, row: 3 },
  甘肃: { column: 5, row: 2 },
  内蒙古: { column: 7, row: 1 },
  黑龙江: { column: 10, row: 1 },
  吉林: { column: 10, row: 2 },
  辽宁: { column: 10, row: 3 },
  宁夏: { column: 6, row: 3 },
  陕西: { column: 7, row: 3 },
  山西: { column: 8, row: 3 },
  北京: { column: 9, row: 2 },
  河北: { column: 9, row: 3 },
  天津: { column: 9, row: 4 },
  山东: { column: 10, row: 4 },
  四川: { column: 5, row: 4 },
  重庆: { column: 6, row: 4 },
  河南: { column: 7, row: 4 },
  云南: { column: 4, row: 6 },
  贵州: { column: 5, row: 5 },
  湖南: { column: 6, row: 5 },
  湖北: { column: 7, row: 5 },
  安徽: { column: 8, row: 5 },
  江苏: { column: 9, row: 5 },
  上海: { column: 10, row: 5 },
  广西: { column: 5, row: 6 },
  广东: { column: 6, row: 6 },
  江西: { column: 7, row: 6 },
  浙江: { column: 9, row: 6 },
  海南: { column: 5, row: 7 },
  澳门: { column: 6, row: 7 },
  香港: { column: 7, row: 7 },
  福建: { column: 8, row: 7 },
  台湾: { column: 10, row: 7 },
};

function numberText(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toLocaleString("zh-CN");
}

function intensity(companyCount: number, maximum: number): number {
  if (companyCount <= 0 || maximum <= 0) return 0;
  return Math.max(1, Math.min(5, Math.ceil(Math.sqrt(companyCount / maximum) * 5)));
}

export function CompanyGeographyMap({
  data,
  unavailable = false,
  selectedRegion,
  selectedCity,
  onSelectRegion,
  onSelectCity,
}: CompanyGeographyMapProps) {
  const [provinceMap, setProvinceMap] = useState<ProvinceMapState>({
    status: "checking",
  });
  const regionsByName = new Map(data?.regions.map((item) => [item.name, item]) ?? []);
  const rankedRegions = data?.regions.filter((item) => item.company_count > 0) ?? [];
  const selected = selectedRegion ? regionsByName.get(selectedRegion) : undefined;
  const maximum = Math.max(1, ...rankedRegions.map((item) => item.company_count));
  const coverage = data ? Number(data.coverage_ratio) * 100 : undefined;

  useEffect(() => {
    const controller = new AbortController();
    loadApprovedProvinceMapAsset(controller.signal)
      .then((asset) => setProvinceMap({ status: "ready", asset }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const reason =
          error instanceof ProvinceMapAssetError
            ? error.message
            : "省级地图资产校验未通过";
        setProvinceMap({ status: "fallback", reason });
      });
    return () => controller.abort();
  }, []);

  const approvedMap = provinceMap.status === "ready" ? provinceMap.asset : undefined;

  return (
    <section className="company-geography-panel terminal-panel" id="company-geography">
      <header className="company-geography-header">
        <div>
          <span>COMPANY GEOGRAPHY · CURRENT REFERENCE</span>
          <h3>上市公司地域分布</h3>
          <p>点击省级地区和城市，将地域条件回填到下方证券横截面。</p>
        </div>
        <div className="company-geography-authority">
          <span>资料观察日</span>
          <strong>{data?.observed_on ?? "—"}</strong>
          <em>{data?.sources.join(" · ").toUpperCase() || "等待权威公司资料"}</em>
        </div>
      </header>

      <div className="company-geography-kpis" aria-label="公司地域资料覆盖">
        <article><span>当前上市公司</span><strong>{numberText(data?.universe_count)}</strong><em>当前上市A股</em></article>
        <article><span>地域资料覆盖</span><strong>{coverage === undefined ? "—" : `${coverage.toFixed(2)}%`}</strong><em>{numberText(data?.classified_count)} 家有省市资料</em></article>
        <article><span>省级地区</span><strong>{numberText(data?.region_count)}</strong><em>有公司记录的地区</em></article>
        <article><span>城市覆盖</span><strong>{numberText(data?.city_count)}</strong><em>按省份内城市去重</em></article>
        <article data-state={data?.unclassified_count ? "warning" : "ready"}><span>未分类</span><strong>{numberText(data?.unclassified_count)}</strong><em>不静默回填主数据</em></article>
      </div>

      <div className="company-geography-body">
        <div className="company-geography-map-wrap">
          <div className="company-geography-map-caption">
            <span>{approvedMap ? approvedMap.manifest.usage_mode === "personal_research" ? "LOCAL PROVINCIAL MAP" : "APPROVED PROVINCIAL MAP" : "PROVINCIAL TILE MAP"}</span>
            <strong>{selected ? `${selected.full_name} · ${selected.company_count}家` : approvedMap ? "全国省级行政区分布" : "全国省级区块分布"}</strong>
            <em>青蓝深度仅表示公司数量，不表示涨跌或行政区面积</em>
          </div>
          <div
            className="company-geography-map-status"
            data-state={approvedMap ? "approved" : "fallback"}
            role="status"
          >
            <strong>
              {approvedMap
                ? approvedMap.manifest.usage_mode === "personal_research"
                  ? "个人研究地图已启用 · 本地GeoJSON"
                  : `审图资产已启用 · ${approvedMap.manifest.approval.review_number}`
                : provinceMap.status === "checking"
                  ? "正在核验本地地图资产 · 当前保持省级区块图"
                  : "地图资产门禁待通过 · 当前使用省级区块图"}
            </strong>
            <span>
              {approvedMap
                ? `${approvedMap.manifest.source.authority} · ${approvedMap.manifest.asset_version}`
                : provinceMap.status === "fallback"
                  ? provinceMap.reason
                  : "仅加载同源、哈希一致且已批准公开展示的SVG"}
            </span>
          </div>
          {unavailable ? (
            <div className="company-geography-empty"><strong>地域资料暂不可用</strong><span>不使用缓存外推或示例公司数。</span></div>
          ) : (
            <>
              <div className="company-geography-map-scroll" data-renderer={approvedMap ? "echarts" : "tiles"}>
                {approvedMap ? (
                  <Suspense fallback={<div className="company-geography-map-loading">正在加载省级地图绘制层</div>}>
                    <CompanyGeographyEChart
                      asset={approvedMap}
                      regions={data?.regions ?? []}
                      selectedRegion={selectedRegion}
                      onSelectRegion={onSelectRegion}
                      onSelectCity={onSelectCity}
                    />
                  </Suspense>
                ) : (
                  <div className="company-geography-tile-map" role="group" aria-label="全国省级公司数量区块地图">
                    {Object.entries(REGION_TILE_LAYOUT).map(([name, placement]) => {
                      const region = regionsByName.get(name);
                      const count = region?.company_count ?? 0;
                      return (
                        <button
                          type="button"
                          key={name}
                          aria-pressed={selectedRegion === name}
                          data-intensity={intensity(count, maximum)}
                          style={{ gridColumn: placement.column, gridRow: placement.row }}
                          title={`${region?.full_name ?? name} · ${count}家`}
                          onClick={() => {
                            onSelectRegion(selectedRegion === name ? "" : name);
                            onSelectCity("");
                          }}
                        >
                          <span>{name}</span>
                          <strong>{numberText(count)}</strong>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
              {approvedMap && (
                <details className="company-geography-keyboard-selector">
                  <summary>键盘选择省级地区</summary>
                  <div role="group" aria-label="全国省级地区键盘选择器">
                    {data?.regions.map((region) => (
                      <button
                        type="button"
                        key={region.code}
                        aria-pressed={selectedRegion === region.name}
                        onClick={() => {
                          onSelectRegion(selectedRegion === region.name ? "" : region.name);
                          onSelectCity("");
                        }}
                      >
                        <span>{region.name}</span>
                        <strong>{numberText(region.company_count)}</strong>
                      </button>
                    ))}
                  </div>
                </details>
              )}
            </>
          )}
          <div className="company-geography-legend" aria-label="公司数量颜色图例">
            <span>少</span>{[1, 2, 3, 4, 5].map((level) => <i data-intensity={level} key={level} />)}<span>多</span>
          </div>
        </div>

        <aside className="company-geography-ranking">
          <header>
            <div><span>{selected ? "CITY RANKING" : "REGION RANKING"}</span><strong>{selected ? `${selected.name}城市排行` : "省级地区排行"}</strong></div>
            {selectedRegion && <button type="button" onClick={() => { onSelectRegion(""); onSelectCity(""); }}>查看全国</button>}
          </header>
          <div>
            {(selected ? selected.cities : rankedRegions).slice(0, 12).map((item, index) => {
              const name = item.name;
              const count = item.company_count;
              const active = selected ? selectedCity === name : selectedRegion === name;
              return (
                <button
                  type="button"
                  aria-pressed={active}
                  className={active ? "active" : ""}
                  key={name}
                  onClick={() => {
                    if (selected) {
                      onSelectCity(active ? "" : name);
                    } else {
                      onSelectRegion(name);
                      onSelectCity("");
                    }
                  }}
                >
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <strong>{name}</strong>
                  <i><b style={{ width: `${count / Math.max(1, selected ? selected.cities[0]?.company_count ?? 1 : maximum) * 100}%` }} /></i>
                  <em>{numberText(count)}家</em>
                </button>
              );
            })}
          </div>
          <footer>
            {data?.other_locations.map((item) => <span key={item.name}>{item.name} {numberText(item.company_count)}家</span>)}
            <span>未分类 {numberText(data?.unclassified_count)}家</span>
          </footer>
        </aside>
      </div>

      <footer className="company-geography-boundary">
        <span>口径：最新有效公司资料快照 × 当前上市A股</span>
        <span>
          {approvedMap
            ? `地图：${approvedMap.manifest.source.title} · ${approvedMap.manifest.usage_mode === "personal_research" ? "仅供个人研究" : approvedMap.manifest.approval.review_number}`
            : "区块图为地域分布示意，不描绘国界或行政区域界线"}
        </span>
        <span>{data?.evidence_boundary ?? "当前参考资料不回填历史研究。"}</span>
      </footer>
    </section>
  );
}
