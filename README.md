# Money Master

Money Master is a financial simulation with hosted and solo play for students. Players
start with Rs1,00,000 and manage 12 months of income, expenses, investments, debt,
insurance, emergencies, marriage and spouse negotiations. The winner is ranked by
Financial Health Score, with net worth used only to break ties.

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

## Player flow

Choose **Solo play** or **Hosted game**. On the first payday, pick a home
and decide whether to buy a bike. Editing the budget adjusts unspent cash.
Recurring living expenses begin in Month 2.

The dashboard shows the current month, net worth, available cash and next
decision. **What changed** summarizes recent events. **Full history** shows
the complete record. Challenges use current game balances and have no effect
on the scoring formula. The health score is the last score reported by the game.

After any required family decision, select **Plan my cash**. The three sample
splits replace the draft. Edit the amounts and check cash, risk and fees
before confirming. Confirmation saves the allocation once for the month.
Then finish the turn. Solo players see a net worth chart after Month 12.
Hosted players wait for their organizer and use the shared leaderboard.

## Hosted competition

The static HTML/JavaScript frontend calls Flask routes. Python engines decide
financial outcomes. Supabase stores state and runs atomic database transactions.
Economic constants are authoritative in `backend/models/constants.py`.

Month 1 creates the initial allocation and locks the turn. For months 2-12,
players review the processed month, make decisions, allocate available cash
(including choosing to retain cash), and lock their turn. Investment choices now
include bank FD, Treasury bill, liquid and arbitrage funds, index and flexi-cap
funds, balanced advantage, Gold ETF, PPF, NPS, and a high-risk business/resale
venture alongside the original stocks, gold, emergency fund and loans. Shared
market scenarios drive returns; game fees, lockups and exits are enforced by the
backend. The dashboard previews liquidity, risk exposure, locked capital, current
fees and maturity, and quotes exact sale fees before confirmation. Product rules
and assumptions are documented in [INVESTMENT_RULES.md](INVESTMENT_RULES.md).
The Investment Horizon Lab is a separate illustrative 1-20 year SIP projection;
it does not extend the 12-month leaderboard.

In Month 1, open **Players → Player Roster** and mark absent anyone who
hasn't started and won't attend. You can restore them before Month 2. Each
participating player must lock every turn. A new game clears attendance.

- **Month 6 · Marriage** opens automatically. The family introduces six
  candidates with visible finances. Choose one or stay single before locking.
  Marriage costs ₹25,000 cash and immediately adds the spouse's assets and debt.
- **Month 7 · Family function** opens automatically for married players.
  Spouse income and expenses start in this same game and recur through Month 12.
  Open **Discuss the budget**, review the interpretation and confirm a decision.
  A refusal is valid. Single players skip the conversation.

The retired optional purchase and relative-help actions are disabled.
The leaderboard displays the highest 50 scores.

## Monthly processing

1. Credit pending asset sales.
2. Add salary and applicable spouse income.
3. Deduct inflation-adjusted living costs, bike savings and household modifiers.
4. Deduct the selected insurance premium.
5. Apply the common market scenario and emergency-fund interest.
6. Apply investment-product returns and fees; matured terms return to cash.
7. Apply events and eligible insurance reimbursements.
8. Deduct bike EMI and amortized loan repayments.
9. Cover deficits from the emergency fund, then an automatic loan if needed.
10. Persist all state, loan changes and logs; calculate Financial Health Score.

Base living expenses are Rs88,000 for City and Rs82,000 for Outer.
Inflation starts in Month 4. Emergency funds earn 0.5% monthly. Voluntary loans
use 1.2% monthly interest; automatic loans use 2.5%. Authored market scenarios
override automatic markets. Auto events and auto markets default to off.

At the end of Month 12, everyone locks before the final advancement command.
The backend refreshes scores from the final portfolios and ends the game
atomically. Asset sales credited next month are blocked in Month 12; investment
product sales pay immediately under their stated exit rules. The separate manual
End Game control remains available.

## Database installation and upgrade

`supabase.sql` is the single authoritative, repeatable schema installation and
upgrade path. It includes investment portfolio storage, transaction functions,
grants and policies. Install it as the database owner in a staging copy first.
Do not apply the standalone investment migration contained in the supplied
archive because it replaces older transaction functions. Local tests cover
fresh installation and repeat installation. See [project state](PROJECT_STATE.md)
for hosted checks.

Use a backup and a staging copy before applying to a live installation with
custom changes.

Do not replay historical migration or repair files after this upgrade. Their older
function definitions can restore obsolete transaction signatures. They remain as
historical records, not an alternative installation sequence.

After installation, create an admin account and add its auth user UUID to
`public.admins`. The signup trigger maintains `public.users`. Financial writes
and transaction RPCs remain restricted to the backend service role.

Schema installation does not author the competition. The optional
`backend/tools/seed_content.py` contains the existing months 2-12 content pack;
running that script replaces existing event and choice rows. Review its contents
before using it on a staging game. Market scenarios remain admin-authored.

## Running locally

Set `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` in `backend/.env` for the intended
development database. Only the backend may use the secret key.
Set the Supabase URL and publishable key in
`frontend/js/config.js` to that same project, then run:

```powershell
python -m pip install -r backend/requirements.txt
python backend/app.py
```

Serve the frontend from another terminal:

```powershell
python -m http.server 8080 --directory frontend
```

Open http://localhost:8080. The frontend automatically uses localhost:5000 when
served on localhost; deployed pages use the backend URL in `frontend/js/config.js`.

## Verification

Run the unit suite from the repository root:

```powershell
python -m unittest discover -s backend/tests -v
```

For the isolated SQL and API tests, install the test database runtime first:

```powershell
npm install --prefix .test-runtime --no-audit --no-fund @electric-sql/pglite@0.3.14
```

The API tests use the real Flask routes and canonical SQL with test-only
authentication and offline AI. They never connect to the configured Supabase.
PGlite uses WebAssembly. Hosted authentication and network access need separate testing.
For native concurrency tests install `psycopg[binary]` and `pgserver` on a
supported Unix host. On Windows use these isolated test dependencies from the
repository root with the project Python environment active.

```powershell
npm.cmd install --prefix .test-runtime/native-pg --ignore-scripts @embedded-postgres/windows-x64
python -m pip install --target .test-runtime/native-pg pg8000
$env:PYTHONPATH = (Resolve-Path '.test-runtime/native-pg').Path
python -m unittest discover -s backend/tests -v
```

Run the isolated browser checks from the repository root with Chrome installed.

```powershell
npm.cmd install --prefix .test-runtime playwright
$env:PLAYWRIGHT_MODULE = (Resolve-Path '.test-runtime/node_modules/playwright').Path
node backend/tests/family_offers_ui.cjs
node backend/tests/admin_flow_ui.cjs
```

Run the deterministic baseline, event-pack and four investment-strategy
12-month comparisons with:

```powershell
python backend/tools/strategy_simulation.py --output .test-runtime/strategies.json
```

See [Project state](PROJECT_STATE.md) for test coverage, [Fresh deployment](DEPLOY_FRESH.md)
for the new database and [Runbook](RUNBOOK.md) for recovery during an event.

## Month 7 on-device spouse conversation

Married players can talk freely in English during **Discuss the budget**. The browser uses its built-in Prompt API when ready. If a download is needed the player chooses whether to start it. Browsers without that API can offer **Download AI** for the local Qwen2.5-0.5B-Instruct model (about 550 MB including its runtime). The browser may need to download files again if it cannot cache them. Use Wi-Fi. Choose **Turn off AI** or **Stop AI** to return to standard replies.

The local model sees the spouse's personality and mood, recent messages and a summary of simulated household finances. Small models can misunderstand a question. Use the game figures to check the exact cost. Conversation memory resets on refresh or when the discussion closes. The game still sends offers, decisions and funding questions to its own backend for validation. Those messages may be saved with the game. Avoid personal information. No AI provider key is required. Both solo and hosted games use the same server rules and confirmation gates.

For developers, the optional worker loads pinned [Transformers.js](https://www.npmjs.com/package/@huggingface/transformers/v/3.8.1) and [Qwen weights](https://huggingface.co/onnx-community/Qwen2.5-0.5B-Instruct/tree/22942cb7d7ba4cc81bb4673549ca4d4614469b5e) only on request. Native availability varies by browser and hardware. See the [Prompt API requirements](https://developer.chrome.com/docs/ai/prompt-api). The browser fixture simulates the native model so regression tests need no model downloads.
