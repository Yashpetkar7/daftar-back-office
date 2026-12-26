# Scorecard: dev set

commit `06bd063`, pack `freight_forwarder@0.1.0`, model backend `mock` (free rule-based stand-in), run 2026-12-26T11:47:20+00:00

| metric | score | target (for the hosted model) |
|---|---|---|
| reader_f1_clean_en | 1.0 | 0.97 |
| reader_f1_ar_bilingual | 0.9961 | 0.92 |
| reader_f1_phone | 0.9619 | 0.85 |
| reader_exact_key_fields | 0.9934 | 0.98 |
| reader_made_up_absent | 2 | 0.0 |
| matcher_recall | 0.9697 | 0.98 |
| matcher_precision | 0.9275 | 0.9 |
| matcher_fix_correct | 0.9531 | 0.85 |
| matcher_writes_without_approval | 0 |  |

Targets in the pack are for the finished system with the hosted model; these scores are the stand-in baseline.
