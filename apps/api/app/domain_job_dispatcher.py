from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from pydantic import TypeAdapter

from .broker_execution_service import BrokerExecutionConfig, BrokerExecutionService
from .durable_task_queue import finalize_domain_job
from .executable_portfolio_service import (
    ExecutablePortfolioConfig,
    ExecutablePortfolioService,
)
from .factor_research_service import FactorResearchService
from .factor_service import FactorCalculationService
from .forward_advancement_service import ForwardAdvancementService
from .forward_stability_service import ForwardStabilityConfig, ForwardStabilityService
from .linear_model_service import LinearFactorModelService, LinearModelConfig
from .portfolio_nav_service import PortfolioNavConfig, PortfolioNavService
from .research_freshness_service import ResearchFreshnessService
from .risk_monitor_service import RiskMonitorConfig, RiskMonitorService
from .score_stability_service import ScoreStabilityConfig, ScoreStabilityService
from .terminal_position_service import TerminalPositionConfig, TerminalPositionService
from .tradeability_service import TradeabilityConfig, TradeabilityService
from .turnover_control_service import TurnoverControlConfig, TurnoverControlService


def _config[ConfigT](config_type: type[ConfigT], parameters: dict[str, Any]) -> ConfigT:
    payload = {key: value for key, value in parameters.items() if key != "run_id"}
    return TypeAdapter(config_type).validate_python(payload)


def execute_domain_job(job_id: UUID, job_type: str, parameters: dict[str, Any]) -> None:
    run_id = UUID(str(parameters["run_id"]))
    if job_type == "factor_calculation":
        request = _config(FactorDateRange, parameters)
        FactorCalculationService().run(run_id, request.start_date, request.end_date)
    elif job_type == "factor_research":
        request = _config(FactorDateRange, parameters)
        FactorResearchService().run(run_id, request.start_date, request.end_date)
    elif job_type == "linear_model":
        LinearFactorModelService().run(run_id, _config(LinearModelConfig, parameters))
    elif job_type == "turnover_control":
        TurnoverControlService().run(run_id, _config(TurnoverControlConfig, parameters))
    elif job_type == "score_stability":
        ScoreStabilityService().run(run_id, _config(ScoreStabilityConfig, parameters))
    elif job_type == "executable_portfolio":
        ExecutablePortfolioService().run(
            run_id, _config(ExecutablePortfolioConfig, parameters)
        )
    elif job_type == "terminal_positions":
        TerminalPositionService().run(run_id, _config(TerminalPositionConfig, parameters))
    elif job_type == "portfolio_nav":
        PortfolioNavService().run(run_id, _config(PortfolioNavConfig, parameters))
    elif job_type == "broker_execution":
        BrokerExecutionService().run(run_id, _config(BrokerExecutionConfig, parameters))
    elif job_type == "research_advancement":
        ResearchFreshnessService().run_advancement(run_id)
    elif job_type == "forward_advancement":
        ForwardAdvancementService().run(run_id)
    elif job_type == "forward_stability":
        ForwardStabilityService().run(run_id, _config(ForwardStabilityConfig, parameters))
    elif job_type == "risk_monitor":
        RiskMonitorService().run(run_id, _config(RiskMonitorConfig, parameters))
    elif job_type == "tradeability":
        TradeabilityService().run(run_id, _config(TradeabilityConfig, parameters))
    else:
        raise ValueError(f"Unsupported durable domain job type: {job_type}")
    finalize_domain_job(job_id=job_id, job_type=job_type, run_id=run_id)


@dataclass(frozen=True)
class FactorDateRange:
    start_date: date
    end_date: date
