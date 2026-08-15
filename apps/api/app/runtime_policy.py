from __future__ import annotations

INTRADAY_FULL_MARKET_REFRESH_SECONDS = 60.0
INTRADAY_FAILURE_COOLDOWN_SECONDS = 300.0
INTRADAY_STALE_AFTER_SECONDS = 180
MARKET_INDEX_CACHE_SECONDS = 60.0


RUNTIME_REFRESH_POLICIES: tuple[dict[str, object], ...] = (
    {
        "code": "market-index-ticker",
        "name": "核心指数滚动行情",
        "source": "TDX",
        "source_refresh_seconds": 60,
        "client_poll_seconds": 60,
        "stale_after_seconds": 180,
        "active_window": "开放交易日盘中；闭市后保留盘后快照",
        "usage_boundary": "用于市场观察，不作为券商成交回报。",
        "state": "active",
    },
    {
        "code": "intraday-market-shadow",
        "name": "全市场盘中横截面",
        "source": "TDX",
        "source_refresh_seconds": int(INTRADAY_FULL_MARKET_REFRESH_SECONDS),
        "client_poll_seconds": 60,
        "stale_after_seconds": INTRADAY_STALE_AFTER_SECONDS,
        "active_window": "开放交易日 09:30–11:30 / 13:00–15:00",
        "usage_boundary": "仅用于盘中观察和人工执行核验，不改写收盘权威层。",
        "state": "active",
    },
    {
        "code": "security-intraday-reference",
        "name": "目标证券实时行情",
        "source": "TDX目标直连 → Tushare授权接口 → AKShare公共快照 → 已核验快照",
        "source_refresh_seconds": 60,
        "client_poll_seconds": 60,
        "stale_after_seconds": 90,
        "active_window": "持仓、智能选股Top50或证券研究抽屉存在目标证券期间",
        "usage_boundary": (
            "盘中时效按TDX 5秒、Tushare 90秒、AKShare 45秒分层；"
            "只更新行情与门禁参考，不改写日线、因子、排名或订单。"
        ),
        "state": "active",
    },
    {
        "code": "market-regime-and-heatmap",
        "name": "市场温度、热力与状态诊断",
        "source": "TDX盘中横截面 / PostgreSQL收盘权威层",
        "source_refresh_seconds": int(INTRADAY_FULL_MARKET_REFRESH_SECONDS),
        "client_poll_seconds": 60,
        "stale_after_seconds": INTRADAY_STALE_AFTER_SECONDS,
        "active_window": "盘中自动使用影子层，闭市后自动恢复权威层",
        "usage_boundary": "盘中70%口径不得冒充100%收盘权威温度。",
        "state": "active",
    },
    {
        "code": "daily-technical-breadth",
        "name": "KDJ分布与布林带宽度",
        "source": "PostgreSQL完整日线",
        "source_refresh_seconds": None,
        "client_poll_seconds": 300,
        "stale_after_seconds": None,
        "active_window": "盘后权威日线完成后更新",
        "usage_boundary": "页面每5分钟检查，但指标不混入未完成盘中日线。",
        "state": "close_only",
    },
    {
        "code": "research-rating",
        "name": "因子、智能选股与量化评级",
        "source": "PostgreSQL冻结T-1证据",
        "source_refresh_seconds": None,
        "client_poll_seconds": None,
        "stale_after_seconds": None,
        "active_window": "盘后研究链完成；下一开放交易日可用",
        "usage_boundary": "盘中行情只参与人工执行核验，不追改当日评级。",
        "state": "close_only",
    },
)
