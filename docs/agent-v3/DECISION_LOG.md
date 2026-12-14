# Linka Agent V3 — owner decision log

## 2026-12-14 — Working-hours closing boundary

**Status:** Explicit owner decision; authorized in the W2 task prompt.

**Decision:** Branch and doctor end times are the **last allowed appointment start**, exactly matching legacy commit `cd14070` and `test_booking_start_window_semantics.py`. “Clinics can take a booking at the last minute.”

**Effect:** This amends the earlier V3 divergence and overrides Business Logic I15.2(هـ) / I15-T16 for V3. The Business Logic source file is unchanged. V3 must return the same appointment start times as `calculate_availability` for identical inputs, including a start exactly at closing.

**Unchanged constraints:** Service buffers still participate in overlap checks against existing appointments, devices and availability blocks. The complete buffered interval does not need to fit inside the branch or doctor working-hours interval. No legacy booking-engine semantics, V2 consumers or production schema were changed by this decision.

**Verification:** `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` compares V3 date windows and exact-slot starts with `calculate_availability` for both branch-hour and doctor-hour boundaries.
