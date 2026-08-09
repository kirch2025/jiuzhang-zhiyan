from __future__ import annotations

import argparse
from decimal import Decimal

from .audit_service import AuditTrailError, PlatformAuditService
from .config_store import ConfigStoreError
from .database import DatabaseUnavailableError


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="Jiuzhang platform audit inspector")
    result.add_argument("command", choices=("status", "initialize"))
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        service = PlatformAuditService()
        if args.command == "initialize":
            overview = service.overview()
            if overview.total_events == 0:
                event_id = service.append(
                    principal=None,
                    category="security",
                    action="security.audit-ledger.initialized",
                    outcome="succeeded",
                    severity="info",
                    method="HARNESS",
                    path="tools/harness.ps1 audit-initialize",
                    status_code=200,
                    duration_ms=Decimal("0"),
                    client_host="localhost",
                    target_type="database_migration",
                    target_id="0036_platform_audit_trail",
                    detail={"source": "controlled_local_initialization"},
                )
                print(f"audit_initialize=created event_id={event_id}")
            else:
                print("audit_initialize=skipped reason=ledger_not_empty")
            return 0
        overview = service.overview()
        integrity = service.verify_integrity()
    except (AuditTrailError, ConfigStoreError, DatabaseUnavailableError) as exc:
        print(f"audit_status=error detail={exc}")
        return 1
    print(
        f"audit_status={'ready' if integrity.valid else 'invalid'} "
        f"total_events={overview.total_events} events_24h={overview.events_24h} "
        f"failed_24h={overview.failed_24h} denied_24h={overview.denied_24h} "
        f"checked_events={integrity.checked_events}"
    )
    return 0 if integrity.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
