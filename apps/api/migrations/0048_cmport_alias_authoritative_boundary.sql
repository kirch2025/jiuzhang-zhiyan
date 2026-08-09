-- CNINFO issuer disclosure published 2018-12-26 states that 000022.SZ was
-- used through T-1 (2018-12-25) and changed to 001872.SZ from T (2018-12-26).
-- Source: https://static.cninfo.com.cn/finalpage/2018-12-26/1205690369.PDF
DO $$
DECLARE
    affected_rows integer;
BEGIN
    UPDATE security_code_alias
    SET valid_to = DATE '2018-12-25',
        metadata = metadata || jsonb_build_object(
            'previous_valid_to', valid_to,
            'validity_evidence_kind', 'issuer_disclosure',
            'validity_evidence_url',
                'https://static.cninfo.com.cn/finalpage/2018-12-26/1205690369.PDF',
            'validity_evidence_summary',
                'Old code valid through T-1 2018-12-25; new code effective 2018-12-26',
            'boundary_verified_at', clock_timestamp()
        )
    WHERE alias_code = '000022.SZ'
      AND canonical_ts_code = '001872.SZ'
      AND valid_to = DATE '2018-12-20';

    GET DIAGNOSTICS affected_rows = ROW_COUNT;
    IF affected_rows <> 1 THEN
        RAISE EXCEPTION
            'Expected exactly one 000022.SZ alias row with valid_to 2018-12-20, found %',
            affected_rows;
    END IF;
END $$;
