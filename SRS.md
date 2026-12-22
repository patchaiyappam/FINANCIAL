# Money Master — Software Requirements Specification

**Version 1.1** · updated 2026-10-20
Architecture decisions: see `ARCHITECTURE_DECISIONS.md`. Product content: see `PRD.md`. This document specifies the system as **actually built** — contracts, invariants, and requirements that code does not self-document.

---

## 1. System Overview

Three-tier: static HTML/JS frontend → Flask (Python) backend → Supabase (PostgreSQL + Auth).

**Reality note:** the original preference was React + Tailwind; the shipped V1 frontend is plain HTML/CSS/JS pages calling the Flask API. This SRS documents reality. A React migration would classify as Level 2+ under ADR-013 and is not currently planned.

```
frontend/*.html  →  Flask (backend/app.py)
                      ├── routes/    player_routes.py, admin_routes.py
                      ├── services/  auth_service, game_service, choice_service
                      ├── engine/    monthly_processor, market_engine,
                      │              event_engine, scoring
                      └── models/    constants.py (single source of tuning truth)
                            ↓
                    Supabase PostgreSQL (+ RPC) / Supabase Auth
```

## 2. Module Responsibilities

- **engine/** — pure game logic. No HTTP, no direct DB writes (ADR-007 discipline). `monthly_processor.process_month_for_player` is the core loop: sales credit → salary → expenses (inflation-adjusted) → existing market growth and emergency interest → investment-lot returns/fees/maturities → events → bike EMI → loan EMI/interest → safety net + discipline grading → risk → net worth → Financial Health Score.
- **investment_engine** — product rules, lot lifecycle, risk/liquidity exposure, FIFO sale and exit fees. Product settings are simulation assumptions in `INVESTMENT_RULES.md`; the investment Horizon Lab is client-side and excluded from persisted competition results.
- **market_engine** — global market path (ADR-009): RNG seeded `GLOBAL:{month}:market`; identical returns for all players. Also net worth and 0–100 risk score.
- **event_engine** — per-player state-driven events (seeded `user_id:{month}:events`) + globally-seeded market events (`GLOBAL:{month}:market_events`) + admin event injection.
- **scoring** — composite Financial Health Score (ADR-008). Pure functions; formula public.
- **services/game_service** — DB reads, score-refreshed leaderboard, `fair_roll` (deterministic per `user_id:month:choice_id`), RPC payload validation.
- **routes/** — HTTP only: auth extraction, input validation, engine invocation, response shaping.

## 3. API Contract (summary)

**Player** (Supabase JWT required except status/leaderboard):
`GET /game-status` · `GET /case-study` · `POST /allocate` (Month 1; exact budget includes investment lots and validates finite nonnegative amounts and bike cost) · `POST /allocate-month` (monthly stocks, gold, emergency fund, investment lots, loan prepayment; cash remainder stays liquid) · `GET /dashboard` (state, refreshed derived score, investment summary, game and logs) · `POST /investment-sale-quote` · `POST /sell-investment` (idempotent request ID and portfolio compare-and-swap) · `GET /leaderboard` (current score desc, net worth tie-break) · existing asset-sale, insurance, loan, marriage and negotiation endpoints.

**Admin** (`admin_required`):
- Game control uses `POST /start-game`, `POST /next-month` with integer `expected_month`, and `POST /end-game`. Start clears gameplay and absence flags.
- Use `GET /admin/roster` and `POST /admin/attendance` with `user_id` and Boolean `absent` for unstarted players in Month 1. Reset is limited to active Month 1.
- `GET /admin/players`, `POST /admin/update-player` and `POST /admin/reset-player` manage players. The panel sends the original snapshot. Corrections to cash, stocks, gold, emergency fund or outstanding debt recompute derived totals. Debt decreases reduce the oldest active loan first.
- `GET /admin/events`, `POST /event`, `DELETE /event/<id>` and market controls manage future months 2–12. Hosted settings control automatic markets and events.
- Guest access uses public `GET /solo/access` and admin-only `POST /admin/solo`
  with mode `open`, `finish` or `paused`. A separate `/solo/` route allowlist
  shares the decision handlers and engine. Guest requests carry a random
  per-game browser credential in Authorization. No Supabase Auth user is created.
  The server stores the digest and a versioned game snapshot, including financial
  decisions, logs and the pending or confirmed negotiation. Guest conversations
  use the offline parser. The server validates access on each action and again
  inside `save_solo_game`, which rejects stale versions and completed games.
  Guest games use generated scenarios, advance on confirmation and have no effect
  on the hosted board or attendance. Games remain stored until explicitly removed.

**Family schedule** — Month 6 requires a spouse choice or single decision. Marriage changes assets and debt and costs ₹25,000 once. Recurring spouse cash flow starts in Month 7. Only married players resolve the Month 7 family function. The client and server enforce the lock requirements. Retired purchase and relative actions return HTTP 410.

## 4. Data Model

The canonical schema defines 24 application tables including `solo_control` and `solo_games`. The singleton `game_control` coordinates player states, monthly actions, allocations, logs, sales and loans. Investment lots live in `player_state.investment_portfolio`. Month 0 action `absent` records attendance for one game. `admins` links to Auth accounts. `admin_history` survives a new game. See [the schema](supabase.sql) for the full field list.

Canonical DDL and upgrade path: `supabase.sql`; it is repeatable and preserves existing rows. Historical migrations are not an installation sequence and must not be replayed after the canonical file. Future household model (`households`, `owners` supertype): pending ADR-001/005 database design — **not yet implemented**.

## 5. Invariants (binding)

1. **Determinism (ADR-000):** all randomness is seeded. Market: global per month. Personal events: per `(user_id, month)`. Choice rolls: per `(user_id, month, choice_id)`. Same inputs → same outputs, always.
2. **Fairness:** no unseeded or per-player randomness may affect ranking. Market outcomes identical for all players in a month.
3. **Atomicity** — `begin_month_transition` validates readiness and reserves processing. `process_month_atomically` commits the next month's player changes together. `finish_game_atomically` closes the final turn. Concurrent changes must respect the processing gate.
4. **History** — preserve processed logs during ordinary play. A deliberate start or Month 1 reset removes the affected gameplay history. The separate admin history retains those operations.
5. **Server authority:** the client never supplies computed financials; net worth is recomputed transactionally and score/risk/net worth views are refreshed from the authoritative portfolio snapshot.
6. **No mid-game changes (ADR-012/013):** Level 3+ deploys and all migrations occur only between games.

## 6. Security Requirements

Use Supabase Auth sessions and server-side admin checks. The canonical schema defines RLS policies and limits financial RPCs to the service role. Keep private credentials in backend environment variables. Admin password recovery requires an allowed callback and an authenticated admin session to save.

## 7. Deployment

Backend: Flask (Render or local `run_backend.bat`). Frontend: static hosting (Netlify, `netlify.toml`). Database: Supabase project; schema via SQL editor.

**Binding pair rule** — Deploy the backend and matching canonical `supabase.sql` together between games. Use `supabase.sql` for repeatable installations and upgrades. Do not replay historical migrations afterward. Any live upgrade requires a reviewed backup and staging rehearsal. See [project state](PROJECT_STATE.md) for installation status.

## 8. Verification Requirements

Any Level 3+ change must demonstrate before deploy: determinism (same inputs twice → identical outputs), cross-player market fairness, score bounds (0–100 at edges: bankruptcy, extreme wealth, deep debt), full 12-month simulation without error, and RPC payload validation. Reference suite: the 9 checks executed for the ADR-008/009 changes (2026-07-12). Performance claims in Section 9 require a load test at the target player count before being marked ✅.

## 9. Non-Functional Requirements

Compliance is stated honestly per requirement; ❌ items are open work, not aspirations recorded as fact.

| Category | Requirement | Status |
|---|---|---|
| Performance | Dashboard under 2 s, leaderboard under 1 s, month under 10 s for 500 players | Requires hosted timings. Loans and sales are fetched in pages and grouped by player. |
| Reliability | Atomic monthly financial writes | Covered by isolated database and lifecycle checks. |
| Availability | Admin recovery and event continuity | [Runbook](RUNBOOK.md) documents recovery. Rehearse before hosting. |
| Scalability | 500 concurrent players | Requires a deployed concurrency test. A local batch is a separate check. |
| Scalability | Multiple simultaneous games | One shared game per database. |
| Auditability | Trace gameplay and corrections | Monthly logs and admin action history. Back up before destructive operations. |
| Security | Auth, RLS and restricted RPC grants | Verify hosted sessions, roles and configuration during staging. |

## 10. Traceability

| Requirement area | Authority |
|---|---|
| Priorities & conflicts | ADR-000 |
| Household / data foundation | ADR-001, ADR-005 (design pending) |
| Events | ADR-004, ADR-006, ADR-011 |
| Business rules discipline | ADR-007 |
| Scoring | ADR-008 |
| Market/economy | ADR-009 |
| AI (future) | ADR-003, ADR-010 |
| Versioning & deploy timing | ADR-012 |
| Change process | ADR-013 + workflow section |
