# SignalDesk: rules for Claude Code

The full spec is `docs/SPEC.md`. Read it before changing anything. If the spec and your instinct disagree, the spec wins. If the spec is unclear, ask the user.

## What it is

One Python service that serves:

1. an MCP server at `/mcp` that a team's own Claude connects to as a custom connector,
2. a team web app at `/app`,
3. a customer portal at `/portal`.

Claude reads calls, transcripts and emails and writes signals in through MCP tools. The app stores them, lets people edit them, and shows each customer only their own visible requests.

## Hard rules

- **No AI inside.** No OpenAI, Anthropic or other model SDK, key or API call anywhere. The "Claude summary" field is plain text that Claude sends in through MCP.
- **Stack:** Python 3.12, FastAPI, the official MCP Python SDK (FastMCP) over streamable HTTP, SQLAlchemy 2 + Alembic, Postgres (`DATABASE_URL` from `.env`), Jinja2 + HTMX + Tailwind. One service, one deploy.
- Check the current MCP Python SDK docs before changing MCP mounting or header handling. Do not guess the API.
- **MCP tools and web routes both call `app/services/`.** Tools never touch the DB directly. Every service function takes `workspace_id` and filters by it. Every write adds an `activity` row (`actor = "claude"` for MCP, the user id for people).
- **No MCP tool may change `portal_visible`, request status, users or keys.** No tool accepts a `portal_visible` or `status` argument.
- **No MCP tool may approve, rename or archive signal categories.** Claude can only use active ones or suggest new ones.
- `log_signal` refuses an empty quote or a missing source.
- Store only the hash of the workspace API key.
- Never commit .env or any secret.
- Never print secrets.
- Keep code plain and commented, functions small. Do not add features that are not in the spec.

## MCP server (SDK v2)

- `mcp==2.x`: FastMCP is now `MCPServer` (`from mcp.server.mcpserver import MCPServer, Context`). Tools read headers with `ctx.headers`; raise `ToolError` for errors Claude can fix.
- `app/main.py` dispatches `/mcp` and `/mcp/...` to `app/mcp_server.py` before FastAPI routing (no trailing-slash redirect). FastAPI's lifespan runs `mcp.session_manager.run()`.
- Streamable HTTP, `stateless_http=True`, `json_response=True`, DNS-rebinding protection off (public server; every request needs a key).
- Tests call tools over HTTP with plain JSON-RPC through `starlette.testclient.TestClient(app)` (`tests/test_phase2_mcp.py`).

## MCP auth

Two ways, both mapping a workspace key to its workspace, both returning 401 for an unknown key (tests cover both):

1. `Authorization: Bearer <workspace_key>` on `/mcp`.
2. Secret path `/mcp/k/<workspace_key>` (for Claude's "No sign-in" option).

## Decisions made with the user

- **Empty start:** the live demo has no pre-filled customers; everything comes from Claude (decided with the user, Dec 2026).
- **Demo key:** the seed reads `DEMO_WORKSPACE_KEY` from env and stores only its hash, so a reset keeps the same key and URL. If it is unset, the seed generates a random key and prints it once.
- **Settings shows the key masked only** (e.g. `/mcp/k/••••••••a9F2`, last 4 chars kept in `workspaces.api_key_last4`), a "Connected" status with the last MCP call time, the 3 setup steps, and the line "Your key is in your setup instructions (SUBMISSION.md)." No reveal button, no regenerate button. This replaces Stitch's "Reveal once".
- **Database:** Neon Postgres via `DATABASE_URL` in `.env`. Tests use a separate `TEST_DATABASE_URL` (a second Neon database or branch) and refuse to run against `DATABASE_URL`, because they drop and recreate tables.
- Git: repo initialised; commit only when the user asks.
- Commit messages never include a `Co-Authored-By` line (or any other AI attribution trailer).

## Team web app (Phase 3)

- Pages in `app/routes/team.py` (read only); every change is an HTMX POST in `app/routes/htmx.py` under `/app/x/...` that calls a service with `actor=str(user.id)`, commits, and returns a partial or `HX-Refresh` / `HX-Redirect`. `ServiceError` -> 400 text, shown as a toast by `base.html`.
- Login: signed session cookie with only `user_id` (`app/auth.py`). `team_user` dependency: no session -> redirect to `/app/login`; customer -> 403. `admin_user` for portal switch, Push all, customer logins, demo reset.
- Templates: `app/templates/base.html`, `team/shell.html` (left menu with counts), `components/ui.html` (pills, chips, tag badge, switch, metric card, activity line), `team/partials/` (signal card, signal edit, evidence item, task row).
- CSS: `npm install` once, then `npm run build:css` after changing templates. It builds `app/static/tailwind.css` from `tailwind.config.js` (Stitch tokens) and the built file is committed, so the deploy needs no Node. `app/static/htmx.min.js` is htmx 2.0.4.
- Kept from the spec over Stitch: no "Log signal" button on Overview (signals come from Claude); no "Execution" links on Request detail (merge form instead); no "Last login" column in Settings (no such field); Push all lives on the Requests list (it acts on the filtered list).
- Signal quotes are never editable in the app. Creating a task from a signal keeps the signal open and shows "Task created".
- People can edit a request's title, description, urgency (and the other fields) inline on Request detail; on a signal card: Edit (priority, tag, category, title), → Create task, and one-click Dismiss. Admins type ARR and segment on Account detail (`accounts.set_segment`). Activity lines show who: "Claude" or the person's name (`views.activity_lines`). Tests: `tests/test_feature11_team_edits.py`.
- "Reset demo data" (admin, Settings) re-runs `scripts.seed.seed_from_env` for the demo workspace only (an empty start) and logs everyone out.

## Customer portal (Phase 4)

- `app/routes/portal.py`: `/portal/login`, `/portal` (My requests), `/portal/logout`. `customer_user` dependency: no session -> `/portal/login`; team user -> 403. Team users cannot log in at the portal, customers cannot log in at `/app/login`.
- The only data source is `services/requests.portal_requests`, which returns `PortalItem` (title = portal_title or title, status, note, raised_at = when *this* account first raised it). Never pass models or other fields to `portal/home.html`.
- No per-request portal page exists, so there is no URL to guess.
- The five spec privacy tests are in `tests/test_phase4_privacy.py` and must keep passing.

## Trust and follow-up features (migration 0003)

All plain code, SQL and templates. No AI.

1. **Quote verification** (`app/services/quotes.py`): `log_source` requires `body` (max 200 KB, `body_hash` stored). Every `log_signal` / `update_signal_quote` sets `signals.quote_status` (verified | close_match | not_found) and `quote_score`: normalise (lowercase, collapse whitespace, straight quotes, quote edge punctuation stripped), exact substring -> verified; else best difflib ratio over word-anchored windows of the quote's length, >= 0.90 -> close_match. not_found is saved but flagged and Claude is told to fix it. Overview "Verified %" = share of signals with quote_status verified. Chips: green "✓ Quote verified", amber "Close match", red "⚠ Not in source". `/app/sources/{id}?signal=` shows the body with the quote highlighted.
2. **Revenue weighting**: `accounts.arr` (whole units) and `workspaces.currency` (default INR). A request's ARR = sum of `arr` over the DISTINCT accounts in its evidence (`requests.arr_for`, SQL, never stored). get_board, find_requests, upsert_feature_request return `arr`; MCP `set_account_arr` logs activity. Requests list sorts by ARR by default (`?sort=accounts` option); Indian formatting via the `money` filter (₹42L, ₹1.2Cr). Overview card "ARR behind open requests" counts each account once. Admins and members add or edit ARR on Account detail; unknown ARR shows "Not set". **The portal never shows ARR** (privacy test).
3. **Server-side de-duplication** (pg_trgm, GIN trigram index on `feature_requests.title`): title score = greatest(similarity, word_similarity both ways). Creating a request when an OPEN request (not merged, not shipped/declined) scores >= 0.45 creates nothing and returns `possible_duplicates` (id, title, similarity, accounts, arr) plus "Add evidence to one of these with request_id, or call again with confirm_new=true if it's truly different." `find_requests` uses the same score (lists >= 0.25). Request detail shows a "Possible duplicates" box with "Merge into this request". Note: plain similarity() alone scores "Weekly Excel export" vs "Scheduled Excel export of expense reports" at 0.26, which is why word_similarity is included.
4. **Shipped emails** (`app/services/outbox.py`): tables `account_contacts` (notify flag) and `outbox_emails` (unique request_id + contact_id + kind). When a request is planned or shipped, Request detail previews recipients (notify contacts on the request's evidence accounts), subject and body; only an admin's "Confirm and send" queues rows, then a FastAPI background task sends them with smtplib when SMTP_HOST/SMTP_FROM are set (sent / failed) or marks them logged (demo mode). Plain-text templates with placeholders and the footer "Sent with SignalDesk". Outbox page in the left menu; Settings shows "Live (SMTP)" or "Demo mode (logged only)". No MCP tool can trigger emails or change status.
5. **Inbox queue** (`app/services/inbox.py`): table `inbox_items` (kind, title, body, status unprocessed | processed | ignored, processed_source_id, created_by). Ways in: Inbox page "Add to inbox" (paste, or upload .txt/.vtt/.md), `POST /inbound/<token>` (`app/routes/inbound.py`, JSON {from, subject, text, received_at}, token hashed in `workspaces.inbound_token_hash` from `DEMO_INBOUND_TOKEN`, 401 for a bad token, 200 KB cap, account matched by sender domain within the workspace only), and 2 items in the test sample data. MCP: `get_inbox`, `log_source(inbox_item_id=...)` (body defaults to the item's text; marks it processed and links the source), `ignore_inbox_item`. Left menu shows the unprocessed count.

## Follow-up features (migrations 0004 and 0005)

All plain code, SQL, dates and templates. No AI. Details in the spec ("Waiting on us, Monday digest and Try it in Claude").

1. **Waiting on us** (`app/services/waiting.py`): per (account, request) pair on planned / building requests, days since the latest delivered outbox email to that account's contacts, else `feature_requests.status_changed_at`. `STALE_AFTER_DAYS` env (default 30). Overview card, Requests tab `?status=waiting` with "Send update" (`/app/requests/{id}?email=update`, a repeatable `update` email kind), MCP `list_waiting`, `get_board` includes `waiting`. Test sample data: GL codes planned 34 days ago (the empty live demo shows none until 30 days pass). Never in the portal.
2. **Monday digest** (`app/services/digest.py`, `app/routes/cron.py`): last 7 days in plain text, `/app/digest` with admin "Send now", `POST /cron/digest/<inbound token>`, `.github/workflows/monday-digest.yml` (03:30 UTC Mondays, `SIGNALDESK_URL` var + `DIGEST_CRON_TOKEN` secret = DEMO_INBOUND_TOKEN). Outbox kind `digest` (no request/contact), one per person per week via `digest_week`. MCP `get_digest`. Overview card "ARR at risk".
3. **Try it in Claude** (`team/partials/try_claude.html`): Overview panel for admins, 4 prompts with copy buttons, `/samples.zip`. Dismiss = activity row `dismiss_try_in_claude` (Reset demo data brings it back).

## Cross-account search (migration 0006)

`search_signals` (`app/services/search.py`): read-only MCP tool for "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days?". Terms match at word starts (Postgres `\m`, case-insensitive) in title, summary, quote or category; filters: types, categories, segment, account_id, since_days (on `sources.occurred_at`). Returns accounts (highest ARR first) and signals with exact quote, quote_status, said_on, `quote_timestamp` and a highlighted-source link. `signals.quote_timestamp` is the last line-start time before the quote (call, transcript, chat only), set by log_signal / update_signal_quote and backfilled by the migration. `accounts.segment` is the size tier (enterprise | mid_market | smb for the demo customers, from `scripts/demo_accounts.py`), set by Claude via `upsert_account` or by an admin on Account detail. `upsert_account` fills a missing segment, never overwrites one. Tests: `tests/test_feature9_search.py`.

## Empty start and customer contacts

- **The live demo starts empty.** `scripts.seed.seed_from_env` (used by `python -m scripts.seed`, Render's `--if-empty` start and Settings → Reset demo data) builds only the workspace, admin + member logins, the 6 categories, the connector key and inbound token. Claude creates accounts, signals, requests, people and contacts from what it is given. An admin adds customer logins in Settings once the account exists; ARR comes from `set_account_arr` or the Account page.
- **Reset also adds the 2 inbox items** (Tunebox call note, Deskhive email) with no account; Claude creates the account while processing.
- **Demo auto-fill** (`scripts/demo_accounts.py`, demo workspace slug `northwind` only): when `upsert_account` creates one of the five demo customers (exact name match only), it sets ARR and tier (`segment`: enterprise | mid_market | smb) and logs `demo_autofill`. Zippy 18L mid_market, Kestrel 24L enterprise, Lumen 9L smb, Tunebox 12L mid_market, Deskhive 15L enterprise, so the Excel request is ₹51L after the three samples. The test sample data uses the same list. Search treats `Mid-market` / `mid market` / `mid_market` as the same tier.
- **Samples name every contact with a .demo email:** Rohan Mehta <rohan.mehta@zippyrides.demo> (call note), Dr. Anil Rao <anil.rao@kestrelhealth.demo> and Meera Iyer <meera.iyer@kestrelhealth.demo> (transcript), Priya Nair <priya.nair@lumenjewels.demo> (email), so the Shipped preview lists all four. The seeded Tunebox inbox call names Kabir Shah <kabir@tunebox.demo>. Tests: `tests/test_feature12_demo_flow.py`.
- **Activity:** `upsert_feature_request` logs one row per call (created / added_signal_ids / updated); a call held back for duplicates logs nothing.
- **Sample data is for tests only:** `seed(sample_data=True)` (the default when tests call `seed()`) builds the 5 accounts, signals, requests, people, contacts and inbox items. It never appears in the live app.
- **Contacts** (`app/services/contacts.py`): MCP `add_contact(account_id, name, contact_email)` (named `contact_email` because no tool may take an `email` argument) and the admin-only Contacts card on Account detail (add, emails on/off). One per account + lower(email). No delete: `outbox_emails.contact_id` cascades, so deleting would erase email history and the Waiting-on-us clock. Adding a contact sends nothing. Tests: `tests/test_feature10_empty_start.py`.

## Unknown revenue and missing contacts (migration 0007)

- **Unknown ARR is NULL, never ₹0.** Every ARR display shows "Not set" with an "Add ARR" link (admins and members may set ARR on Account detail). Helpers in `app/views.py`: `account_arr` filter, `request_arr(arr, not_set, accounts)` global.
- A request's ARR = sum of KNOWN ARR (`requests.arr_parts` -> (sum, accounts not set)); shows "₹18L + 2 accounts not set" or "Not set". MCP replies add `arr_not_set`. Sorting: known ARR, then accounts, then mentions. Requests banner "N accounts have no revenue yet…" links to `/app/accounts?arr=missing`.
- Claude sets ARR only via `set_account_arr` when the source states an amount; instructions rule 14 says "Never estimate revenue."
- Contacts may have no email (`account_contacts.email` nullable). `add_contact` without `contact_email` saves one per account + name; a later call with the address fills it in. The email preview lists them as "Name (Account): no email, add one" with an admin field (`POST /app/x/contacts/{id}/email`); they are never emailed. Never invent emails.
- Demo auto-fill matches the five demo company NAMES only (no domain match).
- Tests: `tests/test_feature13_unknown_revenue.py`.

## Claude-written emails (migration 0008)

- `get_request_contacts(request_id)` (read-only): request title, status, portal_note, and each linked contact with their account's exact quotes, source kind and date. `save_email_drafts(request_id, kind planned|shipped, drafts[{contact_id, subject, body}])`: drafts only, all or nothing; contact linked with an email and not yet emailed; subject one line ≤ 120, body ≤ 2,000, plain text; replaces the unsent draft. Service: `app/services/drafts.py`, table `email_drafts`.
- Request detail: "Draft emails with Claude" shows the copyable prompt; each recipient shows "Drafted by Claude" (· edited by <name> after a person edits, `POST /app/x/email-drafts/{id}`, admins and members) or "Plain template". `outbox.preview`/`queue` use the draft when there is one; queue deletes used drafts. Sending stays the admin's Confirm and send.
- No tool sends email, changes status or approves drafts. Instructions rule 15. Tests: `tests/test_feature14_email_drafts.py`.

## Final polish

- Try it in Claude prompts: call note, "What should we build next?", waiting, "Create a task to follow up with Zippy Rides."
- `get_board` top requests reuse `requests.list_requests` (same order as the Requests page). `create_task` from Claude: owner = first admin (`users.default_owner_id`), due in 3 days IST (`tasks.default_due`); Action Centre labels it "Created by Claude" (`tasks.created_by_claude`, from activity). Admins and members delete an unwanted task with the trash button on its row (`tasks.delete_task`, `POST /app/x/tasks/{id}/delete`, logged as `delete_task`); no MCP tool deletes tasks.
- `/app/digest`: clickable cards, revenue bars, risk and waiting rows, email in a closed disclosure. `/app/requests?days=7` lists requests created in the last 7 days.
- Customer email footer: "Sent with SignalDesk · <BASE_URL>/".
- Landing page: "Ask Claude about your customers" (grouped prompts) and Pricing (2 cards, `SUPPORT_EMAIL` for "Talk to us"). Tests: `tests/test_feature15_prompts.py`, `tests/test_site.py`.

MCP now has **20 tools** (the list lives in `tests/conftest.py` `MCP_TOOLS`).

## Public website

`/` is the marketing site (`app/routes/site.py`, `app/templates/site/home.html`), laid out after saralhire.ai with SignalDesk's own content: hero with a Claude prompt bar, problem, dark "counted" band with the demo's real numbers, conversations-in / ranked-list-out diagram, How it works (4 steps; step 3 is the real screenshot `app/static/img/request-detail.jpg`), who it's for, Get started (login links only), FAQ, dark footer. **Nothing secret on the page**: no key, connector URL, token or password (`tests/test_site.py` plants values and checks). `/samples/<name>` serves only the three sample files; `/samples.zip` downloads them. No fake testimonials or customer logos.

## Signal categories

Per-workspace table `signal_categories` (name, applies_to opportunity|risk|both, status active|suggested|archived, created_by). Unique per workspace on lower(name). `signals.category_id` is nullable; request-type signals need none. Never hard-code categories or put them in summary text.

- New workspaces get defaults: expansion, upsell, renewal, integration, competitor, adoption, other (`services/categories.create_defaults`).
- `whoami` lists active categories with applies_to. `log_signal` takes `category` (must be an active category for that type, case-insensitive) or `suggested_category` (created with status "suggested", activity recorded).
- Phase 3 app: signal cards show the category as the grey chip; the Signals page filters by category; Settings has a "Signal categories" card to list, add, rename, archive, and approve or reject suggested ones (people only).

## Demo data theme

Workspace **Northwind Spend**: a fictional spend-management platform (corporate cards, expense reports, vendor payments) for Indian companies. See `scripts/seed.py` and the spec's "Demo data and flow".

- The live demo starts empty (see "Empty start" above). Team logins: `admin@northwind.demo` (admin), `liam@northwind.demo` (member), password from `DEMO_ADMIN_PASSWORD`. Customer logins are added by an admin after Claude creates the account (e.g. `ops@zippyrides.demo` for Zippy Rides).
- Categories (active): expansion, upsell, contract, integration (opportunity); competitor, adoption (risk).
- Test-only sample data: 5 fictional accounts (Zippy Rides, Kestrel Health, Lumen Jewels, Tunebox Audio, Deskhive Coworking), requests "Auto-map GL codes on card spends" (Zippy Rides + Deskhive, planned, visible) and "Slack alerts for declined cards" (Tunebox, new, hidden), and the `ops@zippyrides.demo` customer login. The Excel export request is never seeded; Claude creates it from the three samples.
- Only `.demo` emails, never real company names. The portal header shows the customer's account name.
- Old theme names (Northwind Analytics and its accounts) must not reappear anywhere.

## Portal privacy rules (tests must pass)

- Customer users reach only `/portal/...`; any `/app/...` route returns 403 for them.
- A request shows in the portal only if `portal_visible` is true AND at least one linked signal belongs to the customer's `account_id`.
- The portal shows only `portal_title` (fallback `title`), `status`, `portal_note` and the date they first raised it. Never quotes, summaries, other accounts, signals, people or tasks.

## Repo layout

```
app/
  main.py            # FastAPI app, mounts /mcp, routes, session middleware
  config.py          # env vars: DATABASE_URL, SECRET_KEY, BASE_URL
  db.py              # engine, session
  models.py          # SQLAlchemy models
  services/          # shared logic used by both MCP tools and pages
    signals.py  requests.py  accounts.py  tasks.py  activity.py
    categories.py  users.py  workspace.py
    quotes.py  outbox.py  inbox.py      # quote checks, customer emails, inbox queue
    search.py  contacts.py              # search_signals; customer contacts
  mcp_server.py      # MCP tool definitions; calls services/, never the DB directly
  auth.py            # login, roles, workspace and account scoping
  routes/
    team.py          # /app/... pages
    portal.py        # /portal/... pages
    htmx.py          # small partial updates
    inbound.py       # POST /inbound/<token>
  templates/
    base.html  components/  team/  portal/
  static/            # built tailwind.css, htmx.min.js, fonts
migrations/          # Alembic
scripts/seed.py      # demo workspace, accounts, users, sample signals
samples/             # call_note.txt, transcript.txt, email.txt
tests/
docs/SPEC.md
render.yaml
```

## Designs

Stitch screens live in `design/stitch/<screen>/code.html` (overview, requests, request_detail, signals, settings, customer_portal_login, customer_portal_home) plus `design/stitch/signaldesk_design_system.md`. Match their layout, spacing and components. Colour tokens and fonts come from the spec's design section (Source Serif 4, Inter, JetBrains Mono; orange `#EA580C` is the only accent). Where a Stitch screen conflicts with the spec, follow the spec.

Screens with no Stitch design (login, Accounts, Account detail, Action Centre, Activity) reuse the same shell and components.

## Commands

- Tests: `pytest` (needs `TEST_DATABASE_URL`; on this network keep Cloudflare WARP on or Neon port 5432 is blocked)
- Run: `uvicorn app.main:app --host 127.0.0.1 --port 8010 --proxy-headers` (port 8000 is taken by another local Docker app)
- Build CSS: `npm run build:css`
- Migrate: `alembic upgrade head`
- Seed: `python -m scripts.seed`
