# Linka Agent V3 — owner decision log

## 2026-12-14 — Working-hours closing boundary

**Status:** Explicit owner decision; authorized in the W2 task prompt.

**Decision:** Branch and doctor end times are the **last allowed appointment start**, exactly matching legacy commit `cd14070` and `test_booking_start_window_semantics.py`. “Clinics can take a booking at the last minute.”

**Effect:** This amends the earlier V3 divergence and overrides Business Logic I15.2(هـ) / I15-T16 for V3. The Business Logic source file is unchanged. V3 must return the same appointment start times as `calculate_availability` for identical inputs, including a start exactly at closing.

**Unchanged constraints:** Service buffers still participate in overlap checks against existing appointments, devices and availability blocks. The complete buffered interval does not need to fit inside the branch or doctor working-hours interval. No legacy booking-engine semantics, V2 consumers or production schema were changed by this decision.

**Verification:** `test_I15_T16_postgres_v3_matches_legacy_start_window_semantics` compares V3 date windows and exact-slot starts with `calculate_availability` for both branch-hour and doctor-hour boundaries.


## 2026-12-14 — Neutral AM/PM clarification

**Status:** Owner-delegated wording decision.

**Decision:** Use the neutral `حضرتك` form, with no feminine default. The eight o'clock clarification is exactly `حضرتك تقصد الساعة ٨ الصبح ولا ٨ بالليل؟`.

**Effect:** The backend formats the two verified candidate times from the current availability result. The model does not invent or infer AM/PM.

**Verification:** `test_LT_01` and `test_LT_02` period-clarification cases in `tools/agent_v3_eval/integrated/test_w1.py`.


## 2026-12-14 — Booking proposal lifetime

**Status:** Explicit owner decision; authorized in the W2 task prompt.

**Decision:** A booking proposal expires 24 hours after creation. The lifetime is configurable.

**Effect:** `expires_at = created_at + agent_v3_proposal_ttl_hours` (default 24 hours). Execution rejects expired proposals without creating an appointment; the agent must prepare and display fresh terms before requesting approval again.

**Verification:** `test_B12_expired_proposal_is_replaced_and_redisplayed` and the PostgreSQL W2 integrated acceptance suite.
