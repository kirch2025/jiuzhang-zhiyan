import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const testDirectory = path.dirname(fileURLToPath(import.meta.url));
const publicDirectory = path.resolve(testDirectory, "../public");
const manifestPath = path.join(
  publicDirectory,
  "maps/china-provinces/asset-manifest.json",
);
const expectedRegions = [
  "北京", "天津", "河北", "山西", "内蒙古", "辽宁", "吉林", "黑龙江",
  "上海", "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南",
  "湖北", "湖南", "广东", "广西", "海南", "重庆", "四川", "贵州",
  "云南", "西藏", "陕西", "甘肃", "青海", "宁夏", "新疆", "台湾",
  "香港", "澳门",
];
const expectedAdcodes = new Set([
  110000, 120000, 130000, 140000, 150000, 210000, 220000, 230000,
  310000, 320000, 330000, 340000, 350000, 360000, 370000, 410000,
  420000, 430000, 440000, 450000, 460000, 500000, 510000, 520000,
  530000, 540000, 610000, 620000, 630000, 640000, 650000, 710000,
  810000, 820000,
]);

test("validates the enabled personal-research province map asset", async () => {
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  assert.equal(manifest.schema_version, "china-province-map-asset-v1");
  assert.equal(manifest.enabled, true);
  assert.ok(manifest.format === "svg" || manifest.format === "geojson");
  assert.ok(manifest.usage_mode === "personal_research" || manifest.usage_mode === "public_release");
  assert.deepEqual(new Set(manifest.region_names), new Set(expectedRegions));
  assert.equal(manifest.region_names.length, expectedRegions.length);
  assert.match(manifest.source.authority, /DataV|自然资源部/);
  assert.match(manifest.source.url, /^https:\/\//);
  assert.match(manifest.license.url, /^https:\/\//);

  if (manifest.usage_mode === "personal_research") {
    assert.equal(manifest.approval.status, "not_required_for_personal_research");
    assert.equal(manifest.approval.public_release_approved, false);
  } else {
    assert.equal(manifest.approval.status, "approved");
    assert.equal(manifest.approval.public_release_approved, true);
    assert.match(manifest.approval.review_number, /\S+/);
    assert.match(manifest.approval.reviewed_on, /^\d{4}-\d{2}-\d{2}$/);
  }
  assert.match(manifest.approval.permitted_use, /\S+/);
  assert.match(manifest.asset_version, /\S+/);
  assert.match(
    manifest.asset_path,
    manifest.format === "svg"
      ? /^\/maps\/china-provinces\/[^/]+\.svg$/
      : /^\/maps\/china-provinces\/[^/]+\.geojson$/,
  );
  assert.match(manifest.sha256, /^[a-f0-9]{64}$/);

  const assetPath = path.join(publicDirectory, manifest.asset_path.slice(1));
  const bytes = await readFile(assetPath);
  assert.equal(createHash("sha256").update(bytes).digest("hex"), manifest.sha256);
  if (manifest.format === "svg") {
    const svg = bytes.toString("utf8");
    assert.match(svg, /<svg\b/i);
    assert.match(svg, /\bviewBox=/i);
    assert.doesNotMatch(svg, /<(?:script|foreignObject|iframe|object|embed|image)\b/i);
    assert.doesNotMatch(svg, /\son[a-z]+\s*=/i);
    for (const region of expectedRegions) {
      const escaped = region.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      assert.match(svg, new RegExp(`\\bname=["']${escaped}["']`));
    }
    return;
  }

  const geoJson = JSON.parse(bytes.toString("utf8"));
  assert.equal(geoJson.type, "FeatureCollection");
  assert.equal(geoJson.features.length, 35);
  const provinceFeatures = geoJson.features.filter(
    (feature) => feature.properties.adcode !== "100000_JD",
  );
  assert.equal(provinceFeatures.length, 34);
  assert.deepEqual(
    new Set(provinceFeatures.map((feature) => Number(feature.properties.adcode))),
    expectedAdcodes,
  );
  assert.equal(
    geoJson.features.filter((feature) => feature.properties.adcode === "100000_JD").length,
    1,
  );
});
