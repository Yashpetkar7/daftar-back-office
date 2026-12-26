# Scorecard: locked set

commit `06bd063`, pack `freight_forwarder@0.1.0`, model backend `mock` (free rule-based stand-in), run 2026-12-26T11:47:24+00:00

| metric | score | target (for the hosted model) |
|---|---|---|
| reader_f1_clean_en | 0.9896 | 0.97 |
| reader_f1_ar_bilingual | 0.9978 | 0.92 |
| reader_f1_phone | 0.9615 | 0.85 |
| reader_exact_key_fields | 0.9932 | 0.98 |
| reader_made_up_absent | 1 | 0.0 |
| matcher_recall | 0.8358 | 0.98 |
| matcher_precision | 0.7887 | 0.9 |
| matcher_fix_correct | 0.8929 | 0.85 |
| matcher_writes_without_approval | 0 |  |

Targets in the pack are for the finished system with the hosted model; these scores are the stand-in baseline.
