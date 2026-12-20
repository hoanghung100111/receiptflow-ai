-- Gold MLOps Mart: Weekly human correction drift by AI pipeline version (Ramp feedback pattern)

SELECT
    date_trunc('week', created_at) AS review_week,
    COALESCE(pipeline_code, 'UNKNOWN') AS pipeline_code,
    COUNT(*) FILTER (WHERE decision_type IS NOT NULL) AS reviewed_cases,
    COUNT(*) FILTER (WHERE edited_field_count > 0) AS human_corrected_cases,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE edited_field_count > 0)
        / NULLIF(COUNT(*) FILTER (WHERE decision_type IS NOT NULL), 0),
        2
    ) AS human_correction_pct
FROM {{ ref('stg_expense_cases') }}
GROUP BY 1, 2
ORDER BY 1 DESC, 2
