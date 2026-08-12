from datetime import date
from pathlib import Path

from app.data_quality import normalize_company_profile

API_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = API_ROOT.parents[1]


def test_company_profile_normalizer_preserves_observation_boundary() -> None:
    result = normalize_company_profile(
        {
            "ts_code": "002760.SZ",
            "com_name": "凤形股份有限公司",
            "chairman": "周政华",
            "manager": "周政华",
            "reg_capital": "10798.8706",
            "setup_date": "19971229",
            "province": "江西",
            "city": "南昌市",
            "website": "www.fengxing.com",
            "employees": 807,
            "main_business": "耐磨材料的研发、生产、销售和技术服务。",
        },
        observed_on=date(2026, 8, 10),
    )

    assert result.issues == []
    assert result.row is not None
    assert result.row["observed_on"] == date(2026, 8, 10)
    assert result.row["setup_date"] == date(1997, 12, 29)
    assert str(result.row["registered_capital_wan"]) == "10798.8706"


def test_company_profile_is_snapshot_backed_and_visible_in_research_drawer() -> None:
    migration = (
        API_ROOT / "migrations" / "0079_security_company_profile_snapshot.sql"
    ).read_text("utf-8")
    repository = (API_ROOT / "app" / "data_repository.py").read_text("utf-8")
    drawer = (
        REPO_ROOT / "apps" / "web" / "app" / "components" /
        "SecurityResearchDrawer.tsx"
    ).read_text("utf-8")

    assert "security_company_profile_snapshot" in migration
    assert "availability_scope text NOT NULL DEFAULT 'observation_snapshot'" in migration
    assert "historical research" in migration
    assert "from security_company_profile_snapshot profile" in repository
    assert "order by profile.observed_on desc" in repository
    assert "公司概况与上市信息" in drawer
    assert "当前参考资料，不回填历史研究" in drawer
