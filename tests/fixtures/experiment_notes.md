# Experiment Notes: Fraud & Anomaly Classifier V3

## Context
During Q4 we ran 18 distillation and calibration experiments to replace `Prod_V2` without adding GPU serving nodes. All evaluations were performed on a frozen 48,000-row temporal holdout split spanning three operational cohorts (`Cohort_A`, `Cohort_B`, `Cohort_C`).

## Key Findings
- **Quantization-aware distillation (`V3_Distilled`)** captures **99.2% of `V3_Large` accuracy** while cutting p95 inference latency by **59%** (58 ms vs 142 ms) and staying under 1.5 GB RAM per worker.
- **Temperature-scaled calibration** reduced Expected Calibration Error (ECE) by **42%** compared to `Prod_V2`, eliminating frequent manual threshold overrides.
- **Rare-class recall on Cohort_B** jumped from 0.781 (`Prod_V2`) to 0.859 (`V3_Distilled`), the single largest gain in the study.

## Risks & Next Steps
1. Cohort_B remains the most sensitive to seasonal volume spikes; deploy shadow scoring for 14 days before full cutover.
2. Monitor memory headroom on legacy 2 GB edge workers (`V3_Distilled` peaks at 1.42 GB).
3. Recommend approving `V3_Distilled` for staged rollout starting in Cohort_A next sprint.
