export const PROVINCE_MAP_MANIFEST_URL =
  "/maps/china-provinces/asset-manifest.json";

export const EXPECTED_PROVINCE_REGION_NAMES = [
  "北京",
  "天津",
  "河北",
  "山西",
  "内蒙古",
  "辽宁",
  "吉林",
  "黑龙江",
  "上海",
  "江苏",
  "浙江",
  "安徽",
  "福建",
  "江西",
  "山东",
  "河南",
  "湖北",
  "湖南",
  "广东",
  "广西",
  "海南",
  "重庆",
  "四川",
  "贵州",
  "云南",
  "西藏",
  "陕西",
  "甘肃",
  "青海",
  "宁夏",
  "新疆",
  "台湾",
  "香港",
  "澳门",
] as const;

const REGION_NAME_BY_ADCODE: Readonly<Record<string, string>> = {
  "110000": "北京",
  "120000": "天津",
  "130000": "河北",
  "140000": "山西",
  "150000": "内蒙古",
  "210000": "辽宁",
  "220000": "吉林",
  "230000": "黑龙江",
  "310000": "上海",
  "320000": "江苏",
  "330000": "浙江",
  "340000": "安徽",
  "350000": "福建",
  "360000": "江西",
  "370000": "山东",
  "410000": "河南",
  "420000": "湖北",
  "430000": "湖南",
  "440000": "广东",
  "450000": "广西",
  "460000": "海南",
  "500000": "重庆",
  "510000": "四川",
  "520000": "贵州",
  "530000": "云南",
  "540000": "西藏",
  "610000": "陕西",
  "620000": "甘肃",
  "630000": "青海",
  "640000": "宁夏",
  "650000": "新疆",
  "710000": "台湾",
  "810000": "香港",
  "820000": "澳门",
};

type ProvinceMapManifest = {
  schema_version: "china-province-map-asset-v1";
  enabled: true;
  usage_mode: "personal_research" | "public_release";
  format: "svg" | "geojson";
  map_name: string;
  asset_path: string;
  asset_version: string;
  sha256: string;
  region_names: string[];
  source: {
    authority: string;
    title: string;
    url: string;
  };
  license: {
    title: string;
    url: string;
  };
  approval: {
    status: "approved" | "not_required_for_personal_research";
    public_release_approved: boolean;
    review_number: string | null;
    reviewed_on: string | null;
    permitted_use: string;
  };
};

type ProvinceGeoJson = {
  type: "FeatureCollection";
  features: Array<{
    type: "Feature";
    properties: Record<string, unknown>;
    geometry: Record<string, unknown>;
  }>;
};

function coordinateSpan(value: unknown): number {
  let minimumLongitude = Number.POSITIVE_INFINITY;
  let maximumLongitude = Number.NEGATIVE_INFINITY;
  let minimumLatitude = Number.POSITIVE_INFINITY;
  let maximumLatitude = Number.NEGATIVE_INFINITY;

  const visit = (coordinate: unknown): void => {
    if (!Array.isArray(coordinate)) return;
    if (
      coordinate.length >= 2 &&
      typeof coordinate[0] === "number" &&
      typeof coordinate[1] === "number"
    ) {
      minimumLongitude = Math.min(minimumLongitude, coordinate[0]);
      maximumLongitude = Math.max(maximumLongitude, coordinate[0]);
      minimumLatitude = Math.min(minimumLatitude, coordinate[1]);
      maximumLatitude = Math.max(maximumLatitude, coordinate[1]);
      return;
    }
    coordinate.forEach(visit);
  };

  visit(value);
  if (!Number.isFinite(minimumLongitude) || !Number.isFinite(minimumLatitude)) return -1;
  return (maximumLongitude - minimumLongitude) * (maximumLatitude - minimumLatitude);
}

function splitHainanMainIsland(geometry: Record<string, unknown>): {
  mainGeometry: Record<string, unknown>;
  islandGeometry?: Record<string, unknown>;
} {
  if (geometry.type !== "MultiPolygon" || !Array.isArray(geometry.coordinates)) {
    return { mainGeometry: geometry };
  }

  const polygons = geometry.coordinates;
  if (polygons.length < 2) return { mainGeometry: geometry };
  let mainIslandIndex = 0;
  let mainIslandSpan = -1;
  polygons.forEach((polygon, index) => {
    const span = coordinateSpan(polygon);
    if (span > mainIslandSpan) {
      mainIslandIndex = index;
      mainIslandSpan = span;
    }
  });

  return {
    mainGeometry: {
      ...geometry,
      coordinates: [polygons[mainIslandIndex]],
    },
    islandGeometry: {
      ...geometry,
      coordinates: polygons.filter((_, index) => index !== mainIslandIndex),
    },
  };
}

export type ApprovedProvinceMapAsset = {
  manifest: ProvinceMapManifest;
  mapData: { svg: string } | ProvinceGeoJson;
  insetMapData?: ProvinceGeoJson;
};

export class ProvinceMapAssetError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ProvinceMapAssetError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function requireRecord(
  value: unknown,
  field: string,
): Record<string, unknown> {
  if (!isRecord(value)) {
    throw new ProvinceMapAssetError(`地图资产清单缺少 ${field}`);
  }
  return value;
}

function requireString(value: unknown, field: string): string {
  if (typeof value !== "string" || value.trim() === "") {
    throw new ProvinceMapAssetError(`地图资产清单缺少 ${field}`);
  }
  return value.trim();
}

function optionalString(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value.trim() : null;
}

function assertExactRegionSet(regionNames: unknown): asserts regionNames is string[] {
  if (!Array.isArray(regionNames) || regionNames.some((name) => typeof name !== "string")) {
    throw new ProvinceMapAssetError("地图资产清单的省级地区集合无效");
  }
  const actual = new Set(regionNames);
  if (
    actual.size !== EXPECTED_PROVINCE_REGION_NAMES.length ||
    EXPECTED_PROVINCE_REGION_NAMES.some((name) => !actual.has(name))
  ) {
    throw new ProvinceMapAssetError("地图资产未完整覆盖受控34个省级地区");
  }
}

function parseManifest(value: unknown): ProvinceMapManifest {
  const manifest = requireRecord(value, "根对象");
  const source = requireRecord(manifest.source, "source");
  const license = requireRecord(manifest.license, "license");
  const approval = requireRecord(manifest.approval, "approval");

  if (
    manifest.schema_version !== "china-province-map-asset-v1" ||
    manifest.enabled !== true ||
    (manifest.format !== "svg" && manifest.format !== "geojson") ||
    (manifest.usage_mode !== "personal_research" && manifest.usage_mode !== "public_release")
  ) {
    throw new ProvinceMapAssetError("省级地图资产尚未启用");
  }

  if (
    manifest.usage_mode === "public_release" &&
    (approval.status !== "approved" || approval.public_release_approved !== true)
  ) {
    throw new ProvinceMapAssetError("公开发布地图尚未完成审批");
  }
  if (
    manifest.usage_mode === "personal_research" &&
    approval.status !== "not_required_for_personal_research"
  ) {
    throw new ProvinceMapAssetError("个人研究地图使用模式未明确");
  }

  const assetPath = requireString(manifest.asset_path, "asset_path");
  const expectedSuffix = manifest.format === "svg" ? ".svg" : ".geojson";
  if (
    !assetPath.startsWith("/maps/china-provinces/") ||
    !assetPath.endsWith(expectedSuffix)
  ) {
    throw new ProvinceMapAssetError("地图资产必须位于受控本地目录且格式匹配");
  }
  const sha256 = requireString(manifest.sha256, "sha256").toLowerCase();
  if (!/^[a-f0-9]{64}$/.test(sha256)) {
    throw new ProvinceMapAssetError("地图资产SHA-256格式无效");
  }
  assertExactRegionSet(manifest.region_names);

  const sourceUrl = requireString(source.url, "source.url");
  const licenseUrl = requireString(license.url, "license.url");
  if (!sourceUrl.startsWith("https://") || !licenseUrl.startsWith("https://")) {
    throw new ProvinceMapAssetError("地图资产来源与许可链接必须使用HTTPS");
  }

  return {
    schema_version: "china-province-map-asset-v1",
    enabled: true,
    usage_mode: manifest.usage_mode,
    format: manifest.format,
    map_name: requireString(manifest.map_name, "map_name"),
    asset_path: assetPath,
    asset_version: requireString(manifest.asset_version, "asset_version"),
    sha256,
    region_names: manifest.region_names,
    source: {
      authority: requireString(source.authority, "source.authority"),
      title: requireString(source.title, "source.title"),
      url: sourceUrl,
    },
    license: {
      title: requireString(license.title, "license.title"),
      url: licenseUrl,
    },
    approval: {
      status:
        manifest.usage_mode === "personal_research"
          ? "not_required_for_personal_research"
          : "approved",
      public_release_approved: approval.public_release_approved === true,
      review_number: optionalString(approval.review_number),
      reviewed_on: optionalString(approval.reviewed_on),
      permitted_use: requireString(approval.permitted_use, "approval.permitted_use"),
    },
  };
}

async function sha256Hex(bytes: ArrayBuffer): Promise<string> {
  if (!globalThis.crypto?.subtle) {
    throw new ProvinceMapAssetError("当前浏览器无法执行地图资产完整性校验");
  }
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (value) =>
    value.toString(16).padStart(2, "0"),
  ).join("");
}

function validateSvg(svgText: string): { svg: string } {
  const document = new DOMParser().parseFromString(svgText, "image/svg+xml");
  const root = document.documentElement;
  if (root.localName !== "svg" || document.querySelector("parsererror")) {
    throw new ProvinceMapAssetError("地图资产不是有效SVG");
  }
  if (!root.hasAttribute("viewBox")) {
    throw new ProvinceMapAssetError("地图SVG缺少viewBox");
  }
  if (document.querySelector("script, foreignObject, iframe, object, embed, image")) {
    throw new ProvinceMapAssetError("地图SVG包含不允许的可执行或外部内容");
  }

  for (const element of document.querySelectorAll("*")) {
    for (const attribute of element.attributes) {
      const name = attribute.name.toLowerCase();
      const attributeValue = attribute.value.trim().toLowerCase();
      if (name.startsWith("on")) {
        throw new ProvinceMapAssetError("地图SVG包含事件处理属性");
      }
      if (
        (name === "href" || name.endsWith(":href")) &&
        attributeValue !== "" &&
        !attributeValue.startsWith("#")
      ) {
        throw new ProvinceMapAssetError("地图SVG包含外部资源引用");
      }
      if (/url\s*\(\s*['\"]?(?:https?:|\/\/|data:)/i.test(attribute.value)) {
        throw new ProvinceMapAssetError("地图SVG样式包含外部资源引用");
      }
    }
  }

  const namedRegions = new Set(
    Array.from(document.querySelectorAll("[name]"), (element) =>
      element.getAttribute("name")?.trim(),
    ).filter((name): name is string => Boolean(name)),
  );
  if (EXPECTED_PROVINCE_REGION_NAMES.some((name) => !namedRegions.has(name))) {
    throw new ProvinceMapAssetError("地图SVG缺少可交互的省级name标记");
  }
  return { svg: svgText };
}

function validateGeoJson(jsonText: string): {
  mapData: ProvinceGeoJson;
  insetMapData?: ProvinceGeoJson;
} {
  let parsed: unknown;
  try {
    parsed = JSON.parse(jsonText);
  } catch {
    throw new ProvinceMapAssetError("地图资产不是有效GeoJSON");
  }
  if (!isRecord(parsed) || parsed.type !== "FeatureCollection" || !Array.isArray(parsed.features)) {
    throw new ProvinceMapAssetError("地图GeoJSON缺少FeatureCollection");
  }

  const foundRegions = new Set<string>();
  const features: ProvinceGeoJson["features"] = [];
  const insetFeatures: ProvinceGeoJson["features"] = [];
  let southChinaSeaBoundaryCount = 0;
  for (const item of parsed.features) {
    const feature = requireRecord(item, "GeoJSON feature");
    const properties = requireRecord(feature.properties, "GeoJSON properties");
    const geometry = requireRecord(feature.geometry, "GeoJSON geometry");
    if (
      feature.type !== "Feature" ||
      (geometry.type !== "Polygon" && geometry.type !== "MultiPolygon") ||
      !Array.isArray(geometry.coordinates)
    ) {
      throw new ProvinceMapAssetError("地图GeoJSON包含无效几何要素");
    }

    const adcode = String(properties.adcode ?? "");
    if (adcode === "100000_JD") {
      southChinaSeaBoundaryCount += 1;
      insetFeatures.push({
        type: "Feature",
        properties: { ...properties, name: "南海诸岛" },
        geometry,
      });
      continue;
    }
    const normalizedName = REGION_NAME_BY_ADCODE[adcode];
    if (!normalizedName || foundRegions.has(normalizedName)) {
      throw new ProvinceMapAssetError("地图GeoJSON包含未知或重复省级地区");
    }
    foundRegions.add(normalizedName);
    const hainanGeometry =
      adcode === "460000"
        ? splitHainanMainIsland(geometry)
        : { mainGeometry: geometry };
    if (hainanGeometry.islandGeometry) {
      insetFeatures.push({
        type: "Feature",
        properties: { adcode: "460000_ISLANDS", name: "南海岛礁" },
        geometry: hainanGeometry.islandGeometry,
      });
    }
    features.push({
      type: "Feature",
      properties: {
        ...properties,
        full_name: properties.name,
        name: normalizedName,
      },
      geometry: hainanGeometry.mainGeometry,
    });
  }

  if (
    foundRegions.size !== EXPECTED_PROVINCE_REGION_NAMES.length ||
    EXPECTED_PROVINCE_REGION_NAMES.some((name) => !foundRegions.has(name))
  ) {
    throw new ProvinceMapAssetError("地图GeoJSON未完整覆盖受控34个省级地区");
  }
  if (southChinaSeaBoundaryCount > 1) {
    throw new ProvinceMapAssetError("地图GeoJSON包含重复南海诸岛示意要素");
  }
  return {
    mapData: { type: "FeatureCollection", features },
    insetMapData:
      insetFeatures.length > 0
        ? { type: "FeatureCollection", features: insetFeatures }
        : undefined,
  };
}

export async function loadApprovedProvinceMapAsset(
  signal?: AbortSignal,
): Promise<ApprovedProvinceMapAsset> {
  const manifestResponse = await fetch(PROVINCE_MAP_MANIFEST_URL, {
    cache: "no-store",
    credentials: "same-origin",
    signal,
  });
  if (!manifestResponse.ok) {
    throw new ProvinceMapAssetError("省级地图资产清单不可用");
  }
  const manifest = parseManifest(await manifestResponse.json());
  const assetUrl = new URL(manifest.asset_path, globalThis.location.origin);
  if (assetUrl.origin !== globalThis.location.origin) {
    throw new ProvinceMapAssetError("地图资产必须与系统同源");
  }

  const assetResponse = await fetch(assetUrl, {
    cache: "force-cache",
    credentials: "same-origin",
    signal,
  });
  if (!assetResponse.ok) {
    throw new ProvinceMapAssetError("省级地图资产不可用");
  }
  const bytes = await assetResponse.arrayBuffer();
  if (bytes.byteLength === 0 || bytes.byteLength > 5 * 1024 * 1024) {
    throw new ProvinceMapAssetError("省级地图资产大小超出门禁");
  }
  if ((await sha256Hex(bytes)) !== manifest.sha256) {
    throw new ProvinceMapAssetError("省级地图资产哈希校验失败");
  }

  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  if (manifest.format === "svg") {
    return { manifest, mapData: validateSvg(text) };
  }
  const { mapData, insetMapData } = validateGeoJson(text);
  return { manifest, mapData, insetMapData };
}
