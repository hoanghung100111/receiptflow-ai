-- Gold Finance Mart: Monthly spend by category, approval status, and STP automation ratio

SELECT
    date_trunc('month', created_at) AS spend_month,
    category_code,
    COUNT(*) AS total_cases,
    COUNT(*) FILTER (WHERE processing_status = 'APPROVED') AS approved_cases,
    COUNT(*) FILTER (WHERE reviewer_user_id = 'SYSTEM_STP_AUTO') AS stp_auto_approved_cases,
    SUM(effective_amount_vnd) FILTER (WHERE processing_status = 'APPROVED') AS approved_spend_vnd,
    SUM(effective_amount_vnd) FILTER (WHERE processing_status IN ('SUBMITTED', 'EXTRACTING', 'READY_FOR_REVIEW')) AS pending_spend_vnd,
    SUM(COALESCE(estimated_cost_usd, 0)) AS total_ai_inference_cost_usd
FROM {{ ref('stg_expense_cases') }}
GROUP BY 1, 2
ORDER BY 1 DESC, 6 DESC NULLS LAST
