"use client";

import { useEffect, useRef, useState } from "react";

const API_BASE = "/api/v1";
const RESULT_LIMIT = 10;

type SecuritySearchItem = {
  ts_code: string;
  symbol: string;
  name: string;
  industry: string | null;
  market: string | null;
  exchange: string;
  list_status: string;
  trade_date: string | null;
  quality_status: string | null;
};

type SecuritySearchResponse = {
  total: number;
  items: SecuritySearchItem[];
};

type SearchState = "idle" | "hint" | "loading" | "ready" | "empty" | "error";

function exchangeLabel(exchange: string) {
  if (exchange === "SSE") return "上交所";
  if (exchange === "SZSE") return "深交所";
  if (exchange === "BSE") return "北交所";
  return exchange;
}

function researchUrl(tsCode: string) {
  return `/market?symbol=${encodeURIComponent(tsCode)}#security-universe`;
}

export function GlobalSecuritySearch() {
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SecuritySearchItem[]>([]);
  const [searchState, setSearchState] = useState<SearchState>("idle");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase() === "k") {
        event.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
        setOpen(true);
      }
    };
    const handleOutside = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    window.addEventListener("keydown", handleShortcut);
    document.addEventListener("pointerdown", handleOutside);
    return () => {
      window.removeEventListener("keydown", handleShortcut);
      document.removeEventListener("pointerdown", handleOutside);
    };
  }, []);

  useEffect(() => {
    const normalized = query.trim();
    if (normalized.length < 2) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const params = new URLSearchParams({
          keyword: normalized,
          list_status: "L",
          limit: String(RESULT_LIMIT),
          offset: "0",
        });
        const response = await fetch(`${API_BASE}/market/securities?${params}`, {
          signal: controller.signal,
        });
        if (!response.ok) throw new Error("security search unavailable");
        const payload = (await response.json()) as SecuritySearchResponse;
        setResults(payload.items);
        setActiveIndex(0);
        setSearchState(payload.items.length > 0 ? "ready" : "empty");
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          setResults([]);
          setSearchState("error");
        }
      }
    }, 200);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [query]);

  function updateQuery(value: string) {
    setQuery(value);
    setResults([]);
    setActiveIndex(0);
    if (!value.trim()) {
      setSearchState("idle");
      setOpen(false);
      return;
    }
    setSearchState(value.trim().length < 2 ? "hint" : "loading");
    setOpen(true);
  }

  function openSelection(item: SecuritySearchItem | undefined) {
    if (!item) return;
    window.location.assign(researchUrl(item.ts_code));
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (event.key === "ArrowDown" && results.length > 0) {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((current) => (current + 1) % results.length);
      return;
    }
    if (event.key === "ArrowUp" && results.length > 0) {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((current) => (current - 1 + results.length) % results.length);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      openSelection(results[activeIndex] ?? results[0]);
    }
  }

  const statusText =
    searchState === "hint"
      ? "至少输入2个字符"
      : searchState === "loading"
        ? "正在查询证券主数据…"
        : searchState === "empty"
          ? "未找到正常上市证券"
          : searchState === "error"
            ? "证券主数据查询暂不可用"
            : null;

  return (
    <div className="global-security-search" ref={rootRef}>
      <div className="global-security-search-control">
        <input
          ref={inputRef}
          className="search global-security-search-input"
          aria-label="全局搜索证券"
          aria-autocomplete="list"
          aria-controls="global-security-search-results"
          aria-expanded={open}
          aria-activedescendant={
            open && results[activeIndex]
              ? `global-security-result-${results[activeIndex].ts_code}`
              : undefined
          }
          role="combobox"
          value={query}
          onChange={(event) => updateQuery(event.target.value)}
          onFocus={() => query.trim() && setOpen(true)}
          onKeyDown={handleKeyDown}
          placeholder="代码 / 名称"
        />
        <kbd aria-label="快捷键 Control K">Ctrl K</kbd>
      </div>

      {open && (statusText || results.length > 0) ? (
        <div className="global-security-search-panel" id="global-security-search-results" role="listbox">
          {statusText ? <div className={`global-search-status ${searchState}`}>{statusText}</div> : null}
          {results.map((item, index) => (
            <a
              id={`global-security-result-${item.ts_code}`}
              className={index === activeIndex ? "active" : ""}
              href={researchUrl(item.ts_code)}
              key={item.ts_code}
              role="option"
              aria-selected={index === activeIndex}
              onMouseEnter={() => setActiveIndex(index)}
            >
              <span className="global-search-security">
                <strong>{item.name}</strong>
                <em>{item.ts_code}</em>
              </span>
              <span className="global-search-metadata">
                <i>{item.industry ?? item.market ?? "行业待补充"}</i>
                <b>{exchangeLabel(item.exchange)}</b>
              </span>
            </a>
          ))}
          {results.length > 0 ? (
            <footer>
              <span>↑↓ 选择 · Enter 打开</span>
              <span>数据源：PostgreSQL 证券主表</span>
            </footer>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
