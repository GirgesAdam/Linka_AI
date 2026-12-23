# ADR-004 addendum | W1 task updates

> **Owner scope override — 14 December 2026:** At most one active execution task is permitted per conversation. Side questions and corrections preserve/update that task; distinct execution goals are handled sequentially, not as parallel active tasks. This controls any earlier wording below that could be read as allowing multiple active execution tasks.


Accepted for isolated W1. Use a runtime update step. The model has no direct store access. A nineteenth tool would duplicate the checks already performed on the availability request.

A typed booking update points to a validated request in this turn by index and optionally to an open or paused task from this conversation. The model must supply the full current request, carrying forward still-valid constraints. A correction replaces the snapshot, a side question supplies no update, and a new goal gets its own row. Only scoped references and typed request constraints survive. Prices, slots, approval evidence and tool results never become task facts.

Before mutation the runtime locks the conversation and checks the patient, ownership epoch, processing lease and reply window. A savepoint covers the update or terminal handoff. The unique inbound run key and transaction lease prevent replay. Failure discards proposed changes. Expiry is evaluated on context rebuild after seven days without activity. Only the goal and expired status are exposed. Persist the transition with a successful turn, retain history, and defer a background sweep to a later release.

W2 must add evidence binding for proposal approval and cannot treat task completion as domain success.

## Update rules after the pilot runs | 23 December 2026

A plan saves its task from the latest exact lookup of the same turn, with the date and time that the backend resolved. Other calls may stand between them. An update that points at anything else is ignored and the checked reply is still sent. A reply that displays a proposal applies no update, because the proposal already belongs to its task.

## BL-A15 — independent choices | 22 December 2026

In addition to validated availability inputs, a successfully validated multi-service plan may retain explicit service/device references in the same ownership-locked task. Preserve unaffected selections and scope package-device declines to their service. Recompute commercial facts and capacity for each fresh display. The task never confers approval.

## Owner scope reset — active task constraint | 14 December 2026

The owner clarified that Agent V3 maintains at most one active execution task per conversation. A side question or correction preserves/updates that task; a distinct execution request is queued/handled sequentially, not opened as a parallel active task. Existing task expiry remains seven days without activity; expiry never deletes history, and stale price/availability/approval facts are revalidated. This dated constraint controls V3 if the earlier “one row per open goal” wording would permit multiple active execution tasks.

