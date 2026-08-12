from __future__ import annotations

import argparse
import math
import sys
from datetime import date
from typing import Any

from .config_store import EncryptedBootstrapStore
from .database import open_database
from .migrations import apply_migrations


def _eligible_dates(connection: Any) -> list[date]:
    rows = connection.execute(
        """
        with calendar as (
            select cal_date,
                   lead(cal_date, 60) over (order by cal_date) as exit_60_date
            from trade_calendar
            where exchange='SSE' and is_open=true
        ),
        label_bounds as (
            select min(factor_trade_date) as minimum_date,
                   max(factor_trade_date) as maximum_date
            from daily_forward_return_label
        )
        select calendar.cal_date as factor_trade_date
        from calendar cross join label_bounds
        where calendar.exit_60_date is not null
          and calendar.cal_date between label_bounds.minimum_date
                                    and label_bounds.maximum_date
        order by calendar.cal_date
        """
    ).fetchall()
    return [row["factor_trade_date"] for row in rows]


def _backfill_batch(connection: Any, trade_dates: list[date]) -> int:
    connection.execute(
        "select set_config(%s, %s, false)",
        ("statement_timeout", "180000"),
    )
    cursor = connection.execute(
        """
        with calendar as (
            select cal_date,
                   lead(cal_date, 60) over (order by cal_date) as exit_60_date,
                   lead(cal_date, 61) over (order by cal_date)
                       as label_60_available_date
            from trade_calendar
            where exchange='SSE' and is_open=true
        ),
        mapping as (
            select cal_date, exit_60_date, label_60_available_date
            from calendar
            where cal_date=any(%s)
              and exit_60_date is not null
        ),
        targets as (
            select label.ts_code, label.factor_trade_date,
                   mapping.exit_60_date,
                   mapping.label_60_available_date,
                   case
                       when label.entry_hfq_open > 0
                        and exit_bar.close is not null
                        and exit_factor.adj_factor is not null
                       then (
                           exit_bar.close * exit_factor.adj_factor
                       )::double precision / label.entry_hfq_open - 1
                   end as forward_return_60
            from daily_forward_return_label label
            join mapping on mapping.cal_date=label.factor_trade_date
            left join daily_bar exit_bar
              on exit_bar.ts_code=label.ts_code
             and exit_bar.trade_date=mapping.exit_60_date
            left join adjustment_factor exit_factor
              on exit_factor.ts_code=label.ts_code
             and exit_factor.trade_date=mapping.exit_60_date
            where label.exit_60_date is null
        )
        update daily_forward_return_label label
        set exit_60_date=targets.exit_60_date,
            forward_return_60=targets.forward_return_60,
            label_60_available_date=targets.label_60_available_date,
            calculated_at=clock_timestamp()
        from targets
        where label.ts_code=targets.ts_code
          and label.factor_trade_date=targets.factor_trade_date
        """,
        (trade_dates,),
    )
    connection.commit()
    return int(cursor.rowcount or 0)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="有界补齐5/20/60日LightGBM研究所需的60日PIT收益标签"
    )
    parser.add_argument("--batch-size", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.batch_size <= 100:
        parser.error("--batch-size必须在1到100之间")

    store = EncryptedBootstrapStore()
    with open_database(store) as connection:
        apply_migrations(connection)
        dates = _eligible_dates(connection)
        batch_count = math.ceil(len(dates) / args.batch_size) if dates else 0
        print(
            f"eligible_dates={len(dates)} batch_size={args.batch_size} "
            f"batch_count={batch_count}",
            flush=True,
        )
        total_rows = 0
        for offset in range(0, len(dates), args.batch_size):
            batch = dates[offset : offset + args.batch_size]
            batch_number = offset // args.batch_size + 1
            updated = _backfill_batch(connection, batch)
            total_rows += updated
            progress = round(batch_number * 100 / max(1, batch_count), 1)
            print(
                f"batch={batch_number}/{batch_count} progress={progress}% "
                f"dates={batch[0]}..{batch[-1]} updated_rows={updated} "
                f"total_rows={total_rows}",
                flush=True,
            )
        summary = connection.execute(
            """
            select count(forward_return_60)::bigint as ready_60,
                   count(*) filter (
                       where exit_60_date is not null
                   )::bigint as processed_60,
                   max(label_60_available_date) as max_60_available
            from daily_forward_return_label
            """
        ).fetchone()
        if summary is None:
            raise RuntimeError("60日标签回补完成，但数据库未返回汇总结果")
        print(f"summary={dict(summary)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
