-- ANALYZE is executed only after bounded bulk research-data jobs or by the
-- explicit operator command.  PostgreSQL's MAINTAIN privilege does not grant
-- SELECT, INSERT, UPDATE, DELETE or schema-change authority.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='jiuzhang_app') THEN
        GRANT MAINTAIN ON TABLE
            daily_price_limit,
            fundamental_factor_monthly_snapshot,
            fundamental_factor_candidate_snapshot,
            growth_breakout_condition_event,
            financial_report_metric,
            security_top_holder,
            daily_st_status
        TO jiuzhang_app;
    END IF;
END
$$;
