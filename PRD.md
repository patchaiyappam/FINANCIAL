# Money Master - Product Requirements Document

Owner — A. Patchaiyappan. Current rules for the 12-month event.
This document reflects executable behavior; historical design documents may
describe older costs, marriage timing or future household architecture.

## Purpose and audience

Money Master is a financial life simulation for college students at a live
competition. The administrator controls the pace while students learn through
the financial consequences of their decisions.

## Two ways to play

The hosted competition uses the existing event logins, shared months and
leaderboard. The admin starts, advances and ends that game as before.

Under **Control → Solo play · Automatic**, choose a setting and select
**Apply guest setting**. This applies only to independent games.

| Setting | Start or replay | Continue a saved game |
| --- | --- | --- |
| Open | Yes | Yes |
| Finish current games only | No | Yes |
| Pause everyone (initial setting) | No | Paused until reopened |

Guests select **Play solo** on the home page without an account. A game starts
when the initial allocation is confirmed. This opens Month 2 automatically.
Completing each following month advances only that guest. Solo play generates
its own markets and events. Marriage is in Month 6 and married players discuss
the family function in Month 7. Month 12 shows a personal score and net worth.
No guest appears in the hosted roster, readiness checks or standings.

Progress saves after confirmed decisions. Resume in the same browser profile.
Clearing site data removes access. Anyone using that profile can resume the game.
On a shared machine use separate browser profiles. Only completed games offer
a replay, and only while open. Pausing preserves saves and completed scores.

## Game structure

There are 12 months. Month 1 starts with Rs1,00,000 and the initial allocation.
The initial living-cost buckets remain cash reserves; the engine charges
recurring living expenses from Month 2 onward. A bike down payment is consumed.

From Months 2-12, the engine adds Rs1,00,000 salary and processes the month.
Players then make decisions and submit their monthly allocation, which may retain
cash. Players with more than Rs0.50 cash must record allocation before locking.

In Month 1, each registered non-admin account must either finish allocation
or be marked absent by an admin. Only accounts without a player state can be
marked absent or restored. Registration for this game closes at Month 2.
Every participant must lock before advancement. Starting a new game clears
attendance and all previous turns. A single-player reset is limited to Month 1.

## Financial decisions

- Lifestyle: City base costs Rs88,000/month; Outer Rs82,000/month.
- Investments: stocks and gold follow a common market scenario; emergency funds
  earn 0.5% monthly. Authored markets take precedence over automatic generation.
- Additional investment lots: 3-month bank FD, 6-month Treasury bill, liquid and
  arbitrage funds, Nifty 50 index, flexi-cap equity, balanced advantage, Gold ETF,
  locked PPF/NPS, and a fictional business/resale venture. Shared market scenarios,
  monthly game fees, early-exit costs and automatic maturities are described in
  INVESTMENT_RULES.md. These are simulation assumptions, not current market rates.
  Month 12 final standings include unmatured and retirement holdings as assets.
- Monthly allocation can buy additional investment products from available cash.
  Sales apply immediately with the quoted exit cost. Month 12 sales credited in
  the next month are blocked because that month is never processed.
- Bike: Rs10,000 down payment, Rs5,000 EMI, three-month lock-in and 50% transport
  savings under the existing rules.
- Asset sales: 10% penalty; proceeds arrive next month.
- Voluntary loans: minimum Rs10,000; 3, 6 or 12-month terms; 1.2% monthly interest.
  Existing debt and EMI limits apply. Forced deficit loans use 2.5% monthly interest.
- Insurance: no cover, Basic (Rs2,500/month, 50% eligible coverage), or Comprehensive
  (Rs6,000/month, 80%). Premiums begin at subsequent monthly processing.
  Medical and emergency cash losses are eligible; market losses are not.
- Optional purchases and relative-help actions are disabled for this competition.

Inflation is 0.5% monthly from Month 4. The dashboard distinguishes base living
costs from current household costs, including inflation, bike savings, spouse
expenses and relationship/negotiated modifiers. Insurance premiums and loan EMIs
are separate obligations.

## Marriage and spouse

**Month 6 — marriage.** The family automatically presents six profiles. Show
income, expenses, starting assets and debt before the player chooses. The player
must choose a spouse or stay single to lock the turn. Both decisions are final.
Staying single costs nothing. Marriage requires ₹25,000 available cash. Apply
the wedding cost and spouse assets and liabilities once. Keep the existing game,
player account and turn history. Do not pay a spouse salary or charge recurring
spouse expenses during Month 6.

**Months 7–12 — shared household.** Apply recurring spouse income and expenses
once per monthly transition to that same player. Single players retain their
individual budget.

**Month 7 only — family function.** Married players must resolve the family
function budget before locking. The dashboard opens the conversation from
**Discuss the budget**. Show the interpreted message and require confirmation
before applying the rules. A refusal completes the decision. A counteroffer
may require further discussion. Spending on this function is a one-time cost.
The rules engine decides the outcome and satisfaction changes. Offline
interpretation is available. No host toggle or authored proposal can replace
this round. Months 8–12 have no required spouse chat.

## Events and content

Auto events and auto markets default to off. Admin-authored events and markets
remain effective in manual mode. Automatic personal events, when enabled, depend
on player state and deterministic seeds. All players share the monthly market path.

The repository contains a months 2-12 event/optional-choice seed pack. Its presence
does not imply it is installed in any live database. Event categories are preserved
from admin entry or seeding through processing and insurance classification.

## Winning and completion

Financial Health Score weights remain:

| Component | Weight |
| --- | ---: |
| Normalized net worth | 40% |
| Emergency-fund liquidity | 15% |
| Debt control | 15% |
| Risk protection | 15% |
| Discipline | 15% |

Leaderboard order is Financial Health Score descending, then net worth descending.
Monthly processing calculates the score. Dashboard and leaderboard views also
recalculate derived score and net worth from current holdings so purchases and
sales are reflected before the next monthly roll. Final completion, after Month 12
turns are locked, refreshes it from the final portfolios before ending the game.

## Operational status

See [Project state](PROJECT_STATE.md) for current verification and limitations.
The public leaderboard shows up to 50 players. Rehearse the deployed frontend,
authentication and database together before an event.

No divorce, children, separate household accounts or other future mechanics are
introduced by this implementation.
