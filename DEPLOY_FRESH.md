# Money Master · Fresh database setup

Use this guide for an empty Supabase project between games. Keep the old
project and backup intact until the rehearsal passes. The SQL, Flask backend
and static frontend must come from the same revision.

## Solo play upgrade

For an existing installation on the previous hosted release, run only
[solo_play.sql](solo_play.sql) in the matching project between events before
deploying the new code. A fresh install already includes it. Verify guest access
starts paused and hosted logins still work. Reapplying preserves the chosen mode
and saved games. Use **Control → Solo play · Automatic** to change access.

## 1. Install the schema

1. Check the project reference in the dashboard address. Select the **new** project.
2. Open SQL Editor and run the entire root [supabase.sql](supabase.sql) as owner.
3. Run the checks below separately. Expect one waiting game in Month 1, one
   case study, six spouse options and seven rows of functions. The last three
   columns should be true, false and false respectively.

```sql
select current_month, game_status,
       (select count(*) from public.case_study) as cases,
       (select count(*) from public.spouse_archetypes where id <> 'single') as spouses
from public.game_control where id = 1;

select p.proname, pg_get_function_arguments(p.oid) as arguments,
       has_function_privilege('service_role', p.oid, 'execute') as backend,
       has_function_privilege('anon', p.oid, 'execute') as anonymous,
       has_function_privilege('authenticated', p.oid, 'execute') as player
from pg_proc p join pg_namespace n on n.oid = p.pronamespace
where n.nspname = 'public'
  and p.proname in ('initialize_player', 'begin_month_transition',
    'process_month_atomically', 'finish_game_atomically', 'player_apply_atomic',
    'sell_asset_atomic', 'admin_game_action')
order by 1;
```

The root script installs tables, RLS, grants, triggers and functions together.
Skip all old migration, attendance and repair scripts. Replaying them can
replace the current functions or change real attendance. If installation
fails, record the first error and correct the cause before rerunning the file.

## 2. Configure the same project on both sides

- Backend — set `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` in `backend/.env`
  locally or private environment variables on Render. Use a fresh server-only
  secret key (`sb_secret_…`) for backend access. Keep it out of the frontend,
  screenshots and source control.
- Frontend — update `SUPABASE_URL` and `SUPABASE_ANON_KEY` in
  [frontend/js/config.js](frontend/js/config.js) with the same project's URL
  and publishable key (`sb_publishable_…`). Set the deployed API URL to the matching backend.
  Local pages use `http://localhost:5000`.
- In Authentication, disable public signups for a closed event. Add the actual
  admin recovery address to the redirect allowlist. For example,
  `https://YOUR-SITE.netlify.app/admin-login.html?recovery=1` and, for local
  testing, `http://localhost:8080/admin-login.html?recovery=1`.
- Use [README](README.md) to run locally. Publish only the `frontend` directory
  on Netlify. Verify the backend health page at `/health` and check that both
  sites use the intended URLs. Never publish a backend directory or env file.

## 3. Create a dedicated admin

In Authentication → Users create a confirmed user with a real mailbox and a
unique password. Replace only the example email below in both places. Keep
`user_id` exactly as written. The second query must return one row.

```sql
insert into public.admins (user_id)
select id from auth.users where lower(email) = lower('admin@example.com')
on conflict (user_id) do nothing;

select u.email from auth.users u join public.admins a on a.user_id = u.id
where lower(u.email) = lower('admin@example.com');
```

Open `/admin-login.html` and use that email and password. If needed use
**Forgot password?** and open the email on this site. The admin check must
succeed before saving a new password. Create student usernames from **Players**.
Students use their username and password at the main login.

## 4. Rehearse before inviting players

Use disposable accounts and a staging game. **Start Game clears previous
gameplay**. It keeps logins, event content and admin action history.

1. Create two players and one extra test login. Start the game, mark the
   extra account absent, restore it, then mark it absent again. Verify that a
   player cannot enter the admin panel.
2. Allocate ₹1,00,000 for each participating player. Try advancing while one
   is still waiting. Confirm advancement works after both finish.
3. Add a future event and market. Check insurance, loan repayment and a sale.
   Verify that a processed event can no longer be changed during the game.
4. In Month 6 marry one player and keep one single. Verify the one-time
   ₹25,000 cost and the asset and debt changes. Neither player can skip the choice.
5. In Month 7 verify recurring spouse income and costs, open **Discuss the
   budget**, confirm the reply and lock. The single player skips this step.
6. Continue through Month 12. Check the final ranking and no repeated family
   function. Test admin recovery from an actual email and a second browser.
7. Rehearse the expected simultaneous player count on the hosted setup.
   Back up the final event setup. Use [the runbook](RUNBOOK.md) for incidents.

Manual events and markets are optional. Automatic generation starts off.
`backend/tools/seed_content.py` replaces existing events and choices. Review
its content on staging before using it. A normal installation does not need it.

## If something fails

- **PGRST202** — confirm frontend, backend and SQL editor point to the same
  project. Check the function names and arguments above, including
  `initialize_player(p_state jsonb)` and `begin_month_transition(p_expected_month integer)`.
  For installed functions refresh the API cache with `NOTIFY pgrst, 'reload schema';`.
  A missing function requires the complete matching schema.
- **Admin denied** — check the email query in step 3, the current session,
  the callback allowlist and backend availability. Never share passwords or keys.
- **Players incomplete** — check the roster for unstarted accounts during
  Month 1, then allocation, family decisions and turn locks for participants.
- **Deployment rollback** — stop the rehearsal and restore the previous matching
  frontend, backend and database configuration together. Preserve both projects
  until the issue is understood. Rotate any previously exposed server key.
