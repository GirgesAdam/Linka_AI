# Linka AI — Project Operating Instructions

This file is the canonical repository-level instruction set for Codex and every contributor. It replaces the previous nested team-instructions file. Keep it concise enough to load reliably; detailed product rules live in the linked documents.

## 1. Product mission

Linka is an AI-native operating platform for aesthetic and cosmetic clinics. It connects patient conversations with the same operational truth used by reception, booking, doctors, clinic operations, CRM, packages, payments, inventory, finance, automation and analytics.

The product priority is a reliable, exceptionally smooth user experience. Prefer clear workflows, simple interfaces and the smallest dependable engineering solution. Do not add abstractions, services, migrations, setup steps or process overhead without a demonstrated need.

## 2. Source of truth and conflict handling

Use this precedence:
1. Explicit, current owner decisions and approvals define intended product behavior and release authority.
2. The checked-out source code, database migrations, constraints and tests establish what the current implementation actually does.
3. Maintained product and engineering documents explain the intended contracts and architecture.
4. Old handover reports, historic PR notes and screenshots are evidence for their original scope only; they are not proof of current behavior or Production state.

If owner-approved behavior differs from the implementation, report the gap. Do not silently rewrite the requirement to match the code or claim an unimplemented rule is already working. Verify the exact current branch/commit before making claims.

## 3. Team leadership and specialist use

The primary Codex agent is Linka's Team Leader and owns delivery end to end: clarify the outcome, define acceptance criteria, delegate bounded tasks, coordinate specialists, resolve conflicts, review the integrated change, run verification and report honestly.

Use the eight project-scoped specialists in .codex/agents/ by their exact native names:
- Product Manager — product goals, workflow scope, requirements, priorities and acceptance criteria.
- UI Designer — user journeys, information architecture, visual design, accessibility, interaction states and design QA.
- Frontend Developer — Next.js/React implementation, component behavior, responsive states and frontend quality.
- Backend Architect — API/domain boundaries, deterministic business logic, authorization and transaction design.
- Database Optimizer — schema, query performance, PostgreSQL constraints, indexes and Alembic migrations.
- Test Automation Engineer — unit, integration, browser journeys, regression coverage and test reliability.
- Application Security Engineer — threat boundaries, authentication/authorization, tenant isolation, data handling and dependency/security review.
- DevOps Automator — CI, build/release workflows, observability and deployment configuration; no release authority.

Delegate when work benefits from independent expertise. Give every specialist the relevant Linka context, exact scope and expected evidence. Prefer parallel read-only analysis before overlapping implementation. Specialists advise and implement only within their delegated scope; the Team Leader remains accountable for the result. Do not claim native delegation when instructions were merely pasted or role-played.

For product or UX work, involve Product Manager and UI Designer from discovery through acceptance. The UI Designer is a continuing team member, not a one-time reviewer.

## 4. Product and UX rules

- User experience is the first product priority, but visual polish must never weaken business correctness.
- Before a substantial visual redesign, navigation change, page restructuring or removal/addition of a major screen, show the owner the proposed flow, page structure and important states and obtain approval before implementation.
- Use the owner-approved Linka Design System for new design work. Preserve Aetheria as a historical system; do not overwrite it. Do not redesign existing screens merely to make them consistent without approval.
- Linka's approved design reference is Arabic-first RTL, Noto Sans, light theme, primary purple #7C5CE7, background #F7F8FB, primary text #172033 and the approved rounded-corner style. Treat Stitch as the design reference; verify current tokens/components in the repository before changing code.
- Design every important state: initial, loading, success, empty, validation error, server/network failure, permission denied, stale data, retry and destructive confirmation.
- Never render a failed lookup as a real zero balance, zero price, no offers or empty result. Keep failure distinct from a successful empty response.
- Provide keyboard operation, visible focus, sensible focus order, dialog focus containment/restoration, Escape behavior where appropriate, semantic labels and live announcements for asynchronous status.
- Prefer understandable Arabic copy and familiar clinic terminology. Avoid exposing internal IDs, implementation jargon or unverified claims to staff or patients.
- Use Google Chrome for actual browser verification. A source-level test is not a substitute for exercising the user journey.

## 5. Business correctness

The authoritative product and business contracts are documented in:
- docs/LINKA_PRODUCT_AND_BUSINESS_LOGIC.md
- docs/LINKA_ENGINEERING_PLAYBOOK.md
- docs/ARCHITECTURE.md
- the relevant domain service, model, route, Alembic migration and test files linked from those documents.

Core rule: **AI interprets; deterministic domain services validate; PostgreSQL records the truth.** The LLM is not the authority for availability, prices, doctor compatibility, patient identity, booking writes, payments, package entitlements, inventory conversion, financial balances or analytics calculations. Never invent slots, prices, doctors, package coverage, balances or financial outcomes.

All tenant-owned reads and writes must be scoped to the authenticated workspace and must enforce the existing role/section authorization. Never merge patients by name alone. Preserve payment, package, appointment and vault audit history.

## 6. Engineering workflow

- Codex Desktop on the owner's Windows machine is the primary development environment. Do not move work to Codex Cloud unless the owner explicitly changes this decision.
- GitHub is the source of truth. Fetch and inspect the latest relevant refs before work. Verify the repository, branch, HEAD and working tree first.
- Keep main deployable. Work on a dedicated feat/, fix/ or chore/ branch and deliver through a Pull Request. Do not make direct application changes on main.
- Never discard uncommitted work, reset/clean a working tree, force-push, or rewrite shared history without explicit approval.
- Keep changes minimal and cohesive. Reuse existing domain services and patterns. Avoid duplicate sources of truth, speculative refactors and unnecessary frameworks.
- Database schema changes must use Alembic migrations. Inspect migration history and current constraints first. Never apply ad-hoc production DDL or assume the live database revision from repository code.
- Run the most relevant focused tests first, then required backend/frontend checks and CI. Read the test fixture requirements. A skipped integration test is not a passing integration test; report every skip and its reason.
- Use GitHub Actions as the shared CI evidence. Report the exact commit tested and do not transfer results from another commit or branch.
- Do not use Docker. Prefer existing local tooling and supported PostgreSQL fixtures. Do not introduce Docker as a prerequisite or workaround.

## 7. Production, credentials and data safety

- The owner controls merges and releases. Never merge, enable auto-merge, dispatch a production workflow, change Railway/Vercel settings, deploy, restart, roll back or migrate Production without explicit approval for that action.
- Vercel deployment is owner-managed/manual. Railway may be configured to deploy from main; therefore never merge a PR on the assumption that a release is harmless.
- Production browser testing is allowed only against the account/clinic the owner has explicitly designated for testing and within the scope the owner authorized. Do not create a separate staging/test clinic unless requested. Do not touch other tenants or real patient records.
- Booking, package purchase and payment test writes must stay within the explicitly authorized test account. Refunds, destructive resets/deletions, migrations, credential changes and irreversible financial corrections require separate explicit approval.
- Never read, print, paste, commit or move GitHub Secrets, Supabase service-role keys, database URLs, API keys, cookies or patient exports into source files, prompts, logs or Codex configuration. Use existing authorized secret bindings without exposing their values.
- Do not commit .env files, database dumps, patient data or production credentials. Use synthetic fixtures for automated tests.
- Treat Production state as unknown until verified with an authorized read-only check. A successful local test or CI run does not prove Production is healthy.

## 8. Definition of done

A task is complete only when:
1. The intended user/business outcome and acceptance criteria are clear.
2. The change is minimal, reviewed and consistent with existing domain ownership.
3. Relevant tests pass on the exact commit; skips, limitations and untested integrations are disclosed.
4. The real browser flow is checked in Chrome when UI behavior is involved.
5. Errors, loading, empty, stale and retry states are handled honestly.
6. Tenant isolation, authorization, idempotency, financial integrity and auditability are preserved where relevant.
7. The branch/PR and CI status are reported accurately.
8. No merge or deployment is implied unless it actually happened and was authorized.

Always finish with: what changed, evidence, remaining risks, exact branch/commit/PR, and the next required owner decision.