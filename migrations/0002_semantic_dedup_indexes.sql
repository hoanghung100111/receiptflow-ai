-- Composite partial indexes eliminating sequential scans in semantic duplicate detection

CREATE INDEX IF NOT EXISTS idx_extraction_run_semantic_tuple
    ON extraction_run (
        lower(seller_normalized),
        receipt_date,
        total_cost_normalized
    )
    WHERE seller_normalized IS NOT NULL
      AND receipt_date IS NOT NULL
      AND total_cost_normalized IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_extraction_run_tax_invoice
    ON extraction_run (seller_tax_id, invoice_number)
    WHERE seller_tax_id IS NOT NULL
      AND invoice_number IS NOT NULL;
