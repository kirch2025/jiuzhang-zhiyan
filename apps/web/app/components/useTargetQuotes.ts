"use client";

import { useEffect, useMemo, useState } from "react";
import { authFetch } from "./ApplicationAuthGate";

export type TargetQuote = {
  ts_code: string;
  status: "ready" | "stale";
  trade_date: string;
  captured_at: string;
  price: string;
  previous_close: string;
  open: string | null;
  high: string | null;
  low: string | null;
  pct_change: string;
  volume: string;
  amount: string;
  vwap: string | null;
  up_limit: string | null;
  down_limit: string | null;
  limit_source: string | null;
  source: string;
  source_priority: number;
  fallback: boolean;
  quality_status: string;
  age_seconds: number;
  trading_activity: TargetQuoteTradingActivity | null;
};

export type TargetQuoteTradingActivity = {
  status: "ready" | "partial" | "unavailable";
  phase: "intraday_estimate" | "post_close_estimate" | "authority";
  as_of: string | null;
  authority_trade_date: string | null;
  share_basis_date: string | null;
  turnover_rate: string | null;
  turnover_rate_free: string | null;
  volume_ratio: string | null;
  authority_turnover_rate: string | null;
  authority_turnover_rate_free: string | null;
  authority_volume_ratio: string | null;
  turnover_percentile_252: string | null;
  industry_turnover_percentile: string | null;
  history_sample_count: number;
  industry_sample_count: number;
  average_volume_5d: string | null;
  session_progress: string | null;
  volume_label: string;
  turnover_label: string;
  price_volume_direction: "bullish" | "bearish" | "neutral" | "unknown";
  diagnosis: string;
  methodology_version: string;
  evidence_boundary: string;
};

export type TargetQuoteBatch = {
  status: "ready" | "partial" | "unavailable";
  session: "preopen" | "open" | "lunch" | "closed";
  captured_at: string | null;
  requested_count: number;
  received_count: number;
  cache_hit_count: number;
  latency_ms: number;
  source_priority: string[];
  source_error: string | null;
  refresh_after_seconds: number;
  items: TargetQuote[];
  evidence_boundary: string;
};

export function useTargetQuotes(
  tsCodes: string[],
  pollMilliseconds = 3_000,
  includeTradingActivity = false,
) {
  const key = useMemo(
    () => Array.from(new Set(tsCodes.filter(Boolean))).sort().join(","),
    [tsCodes],
  );
  const [batch, setBatch] = useState<TargetQuoteBatch>();

  useEffect(() => {
    const codes = key ? key.split(",") : [];
    if (codes.length === 0) {
      return;
    }
    let active = true;
    let inFlight = false;
    const controller = new AbortController();
    const load = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const response = await authFetch("/api/v1/market/quotes/targets", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ts_codes: codes,
            include_trading_activity: includeTradingActivity,
          }),
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) return;
        const next = (await response.json()) as TargetQuoteBatch;
        if (active) setBatch(next);
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          // Retain the last valid batch during a transient network failure.
        }
      } finally {
        inFlight = false;
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), pollMilliseconds);
    return () => {
      active = false;
      controller.abort();
      window.clearInterval(timer);
    };
  }, [includeTradingActivity, key, pollMilliseconds]);

  const visibleBatch = key ? batch : undefined;
  const byCode = useMemo(
    () => new Map((visibleBatch?.items ?? []).map((item) => [item.ts_code, item])),
    [visibleBatch],
  );
  return { batch: visibleBatch, byCode };
}
