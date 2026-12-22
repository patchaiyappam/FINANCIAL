# Money Master · Current project state

This file, the [PRD](PRD.md), [SRS](SRS.md), [investment rules](INVESTMENT_RULES.md)
and [fresh setup guide](DEPLOY_FRESH.md) describe the current release candidate.
Earlier audits, trial reports, proposals and design records are historical.
Use [supabase.sql](supabase.sql) alone for a new database.

## What players experience

| When | Decision and effect |
| --- | --- |
| Month 1 | Allocate ₹1,00,000. Confirming the initial allocation locks that turn. Unstarted absentees can be marked or restored by the host. |
| Months 2–12 | Review income, costs, markets, events, insurance and loans. Allocate available money, including any cash retained, then lock. |
| Month 6 | Choose one of six visible profiles or stay single. A wedding costs ₹25,000 immediately and combines existing assets and liabilities. The decision is final. |
| Month 7 | Spouse income and expenses begin. Married players resolve the family function budget, including the option to refuse. The confirmed outcome is recorded once. |
| Months 8–12 | Shared expenses and income continue for married players. No further family function is scheduled. |
| Final turn | The host advances after the final locks. Financial Health Score determines rank, with net worth as the tie-breaker. The public board displays the top 50. |

## Host and database changes

- Attendance lasts one game. A late account cannot hold up Month 2 or later.
  Participating players still have to complete each turn.
- Start, reset, attendance, financial corrections and scheduled content changes
  use a database transaction and record the admin operation. Starting a new game
  clears gameplay. Resetting one player is available only in active Month 1.
- Admin debt corrections update active loans. Reductions apply oldest first.
  The panel detects stale balances. Released rounds are locked during play.
- Optional purchase and relative-help endpoints are retired. Spouse profiles
  are free. The family schedule is automatic.
- Admin recovery uses the admin email and a verified session. See the
  [runbook](RUNBOOK.md) for setup and recovery during an event.

## Local verification

**140 tests passed with zero skips** in the full Python suite, including
native PostgreSQL concurrency and the checks from the installation guide.
The two Chrome checks passed separately. The game strategy simulation ran
locally. Authentication tests cover a temporary read failure, an unavailable
service, a failed admin lookup and rejected credentials.

- Flask and a disposable PostgreSQL-compatible database exercise a fresh
  install, repeat installation, transaction rollback, loans, sale credits,
  investment lots, insurance, turn locks and final ranking. The two-player
  rehearsal includes an absent third account, a marriage and a single player.
- Native PostgreSQL tests submit 80 competing balance changes and 25 attempts
  with the same action identifier. They check for lost updates and duplicate
  charges.
- Chrome exercises the real local pages with simulated network responses.
  Coverage includes admin recovery, an expired link, password mismatch,
  marking and restoring attendance, candidate layouts on desktop and mobile,
  affordability, the Month 7 conversation shortcut and a confirmed refusal.
- The isolated batch check advances 500 player states and updates 1,000 loans. Hosted latency and
  simultaneous browser capacity require a separate rehearsal.

## Remaining release checks

The local frontend and backend use a fresh hosted Supabase installation.
All 22 public tables have row-level security enabled. Seven privileged game
functions and six spouse profiles were checked. Public signup is disabled.
No old accounts or game history were imported.

Two concurrent players and one absent account completed a 12-month rehearsal
through local Flask and hosted authentication and storage. The rehearsal
covered attendance, denied admin access, a sale, insurance, a loan, marriage
and staying single, the family budget decision, turn locks and final scores.
The local browser displayed both scores. Temporary users were removed.
The game was returned to Month 1, waiting, with the admin account retained.

## Production targets

- Publish `frontend/` to [financialwar](https://financialwar.netlify.app/).
  Supabase uses this site as its default URL and allows the admin recovery
  redirect at `https://financialwar.netlify.app/admin-login.html?recovery=1`.
- Use `https://financial-pecc.onrender.com` for the production API and
  `https://orwfuviymswskselaepv.supabase.co` for Supabase. Local pages
  keep using the local Flask server.
- The Render API accepted a session from the new Supabase admin and denied
  anonymous admin access. The roster, player list, events, market preview and
  leaderboard were readable. A separate 12-month rehearsal through Render
  verified two participants, one absentee and the final ranking. The test
  accounts were removed and the game returned to Month 1 waiting.
- After publishing, check the served `/js/config.js` against both URLs and
  verify admin and player access on the public site. Check recovery email
  delivery, event content, market scenarios and audience capacity before invitations.
