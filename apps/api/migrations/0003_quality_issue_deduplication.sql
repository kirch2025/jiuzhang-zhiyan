WITH ranked_open_issues AS (
    SELECT
        id,
        row_number() OVER (
            PARTITION BY dataset, natural_key, rule_code
            ORDER BY created_at DESC, id DESC
        ) AS issue_rank
    FROM data_quality_issue
    WHERE status = 'open'
)
UPDATE data_quality_issue
SET status = 'resolved'
WHERE id IN (
    SELECT id
    FROM ranked_open_issues
    WHERE issue_rank > 1
);

CREATE UNIQUE INDEX IF NOT EXISTS data_quality_issue_unique_open_idx
    ON data_quality_issue(dataset, natural_key, rule_code)
    WHERE status = 'open';
