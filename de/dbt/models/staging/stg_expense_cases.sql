-- Staging model normalizing canonical ReceiptFlow ExpenseCases for analytics marts

SELECT
    ec.expense_case_id,
    ec.case_code,
    ec.submitter_user_id,
    ec.expense_report_id,
    ec.category_code,
    ec.processing_status,
    ec.sync_status,
    ec.required_approval_tier,
    ec.created_at,
    ec.updated_at,
    rd.decision_type,
    rd.reviewer_user_id,
    rd.final_seller,
    rd.final_currency,
    COALESCE(rd.base_total_cost_vnd, er.base_total_cost_vnd, 0) AS effective_amount_vnd,
    COALESCE(jsonb_array_length(rd.edited_fields_json), 0) AS edited_field_count,
    er.pipeline_code,
    er.estimated_cost_usd
FROM public.expense_case AS ec
LEFT JOIN public.submission_version AS sv
    ON sv.expense_case_id = ec.expense_case_id
   AND sv.version_number = ec.current_version_number
LEFT JOIN public.extraction_run AS er
    ON er.submission_version_id = sv.submission_version_id
LEFT JOIN public.review_decision AS rd
    ON rd.submission_version_id = sv.submission_version_id
