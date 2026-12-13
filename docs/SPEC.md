# SignalDesk build spec

Dec 11, 2026 · @Girisha

SignalDesk is an MCP server plus a web app. A team's own Claude reads customer calls, transcripts and emails and writes signals in; the app stores them, lets people edit them, and shows each customer their own requests in a private portal. No AI runs inside the app.

## PRD: problem and goal

The MVP must let an assessor type a request in Claude, see real signals appear in SignalDesk, edit them, and log in as a customer to see only that customer's requests.

### Problem

- Customer success teams hear requests, upsell chances and risks on calls and in emails. These stay in notes and inboxes, so nobody sees that 12 accounts asked for the same thing.
- Customers raise a request and never hear back. Public roadmaps don't help, because deals and notes about people must stay private.

### Goal

One shared board where every signal carries the quote that proves it, counted across accounts, plus a private portal per customer.

### Hard rules from the assignment

- Work from Claude: a request in Claude creates something real in the app through MCP.
- A person can open the app and edit what Claude created.
- Live on the internet, with test logins.
- No AI inside: no OpenAI, Anthropic or other model keys or SDK calls anywhere in the code.

### Success measures for the demo

| Measure | Target |
| --- | --- |
| Claude request to signals visible in the app | Under 30 seconds |
| Signals with a quote and a source attached | 100% |
| Duplicate requests after Claude logs 3 sources that mention the same need | 0 (one request, 3 pieces of evidence) |
| Private items visible in the customer portal | 0 |
| Setup steps for an assessor to connect Claude | 3 or fewer |

## PRD: users and stories

Three kinds of user touch SignalDesk: the team member who works in Claude, the team member who works in the app, and the customer who only sees the portal.

| User | Where they work | Main need |
| --- | --- | --- |
| CSM (team member) | Claude, then the app | Turn calls and emails into signals fast, without typing them twice |
| Team admin | The app | Connect Claude, invite teammates, create customer logins, choose what customers see |
| Product lead | The app | See which requests matter most across accounts, with proof |
| Customer contact | Portal only | See what happened to the requests they raised |

### User stories

1. As a CSM, I paste a call note into Claude and ask it to log the signals, so that requests, opportunities and risks appear in SignalDesk with the quote attached.
2. As a CSM, when Claude reads a second account asking for the same feature, it adds evidence to the existing request instead of creating a duplicate.
3. As a CSM, I edit a signal's title, priority or tag, and I can dismiss a wrong one.
4. As a CSM, I turn an opportunity or risk into a task in one click.
5. As a product lead, I sort requests by number of accounts and open one to read every quote behind it.
6. As a product lead, I set a request's status (new, planned, building, shipped, declined) and write a short customer-facing note.
7. As an admin, I switch a request to visible in the portal, one at a time or with Push all to portal.
8. As an admin, I copy the MCP URL and key from Settings and connect Claude in three steps.
9. As an admin, I see an activity log of every write Claude made.
10. As a customer, I log in and see only my own requests that the team made visible, each with its status and note, and nothing else.

## PRD: MVP scope

Build one demo workspace with team and customer logins, the MCP server, six team screens and the portal. Everything else waits.

| In the MVP | Out (pitch it as later) |
| --- | --- |
| One seeded workspace, many accounts | Self-serve signup and billing |
| MCP server with 20 tools | HubSpot or Salesforce sync |
| Team screens: Overview, Requests, Request detail, Signals (opportunities and risks), Accounts, Account detail with People, Action Centre, Activity, Settings | Slack alerts |
| Customer portal with login | Email notifications beyond planned / shipped / update and the Monday digest |
| Edit, merge, dismiss, create task, portal switch, Push all to portal | Customer voting and comments |
| CSV export of evidence | Single sign-on |

### Acceptance criteria

- [ ] Claude, connected as a custom connector, can call every tool, and each write shows in the app on refresh.
- [ ] `log_signal` refuses a signal without a quote and a source.
- [ ] `upsert_request` with a title close to an existing one returns that request's id so Claude can attach evidence instead of duplicating; the app can also merge two requests by hand.
- [ ] Request list shows account count, mention count, first mentioned date, urgency and status.
- [ ] Request detail shows every quote with its account, source type and date.
- [ ] No MCP tool can change portal visibility or a customer login.
- [ ] A customer login sees only requests that are visible and linked to their own account. No quotes, no other account names, no signals, no people facts.
- [ ] Every Claude write is recorded in the Activity log with the tool name.
- [ ] The code contains no AI model SDK or key.
- [ ] Deployed on a public HTTPS URL with seeded demo data and test logins.

## Architecture: overview

&#91;embedded content: SignalDesk architecture · one service, one database\]

Claude connects over HTTPS with the workspace API key; team members and customers log in through the browser. All three entry points call the same services, so the same rules and the activity log apply to every write.

## Architecture: stack and deployment

One Python service serves the web pages, the portal and the MCP endpoint, backed by one Postgres database. One service means one deploy, one URL and no CORS.

| Layer | Choice | Why |
| --- | --- | --- |
| Language | Python 3.12 | Matches your Analyst CRM work |
| Web framework | FastAPI | Async, typed, easy to mount the MCP app beside the pages |
| MCP server | Official MCP Python SDK (FastMCP), streamable HTTP, mounted at `/mcp` | Works as a Claude custom connector over HTTPS |
| Pages | Jinja2 templates + HTMX for in-place edits + Tailwind CSS | No separate front-end build; edits feel instant |
| Database | Postgres on Neon (free tier), SQLAlchemy 2 + Alembic | Data survives redeploys, unlike files on Render |
| Auth | Session cookie (Starlette SessionMiddleware), bcrypt passwords | Simple, enough for team and customer logins |
| MCP auth | Per-workspace API key, sent as `Authorization: Bearer <key>` | Claude's custom connector offers an API key sign-in |
| Hosting | Render web service, HTTPS on the default port | Claude can't connect to a URL with a custom port |
| Tests | pytest + httpx | Covers tools and portal privacy |

### Repo layout

```
signaldesk/
  app/
    main.py            # FastAPI app, mounts /mcp, routes, session middleware
    config.py          # env vars: DATABASE_URL, SECRET_KEY
    db.py              # engine, session
    models.py          # SQLAlchemy models
    services/          # shared logic used by both MCP tools and pages
      signals.py  requests.py  accounts.py  tasks.py  activity.py
    mcp_server.py      # MCP tool definitions; calls services/, never the DB directly
    auth.py            # login, roles, workspace and account scoping
    routes/
      team.py          # /app/... pages
      portal.py        # /portal/... pages
      htmx.py          # small partial updates
    templates/
      base.html  components/  team/  portal/
    static/            # built tailwind.css, htmx.min.js, fonts
  migrations/          # Alembic
  scripts/seed.py      # demo workspace, accounts, users, sample signals
  samples/             # call_note.txt, transcript.txt, email.txt for the demo
  tests/
  docs/SPEC.md         # this doc, exported as Markdown
  CLAUDE.md            # rules for Claude Code
  render.yaml
```

Rule: MCP tools and web routes both call `services/`, so the same validation and activity logging apply whether Claude or a person makes a change.

### Environment

| Variable | Example |
| --- | --- |
| `DATABASE_URL` | Neon Postgres connection string |
| `SECRET_KEY` | Random 32+ characters for sessions |
| `BASE_URL` | `https://signaldesk.onrender.com` |
| `STALE_AFTER_DAYS` | Optional, default `30`: days without a customer email or status change before a planned or building request counts as "Waiting on us" |

The seed script prints the workspace API key once. Store only its hash.

## Architecture: data model

Every table has `workspace_id`, and every query filters by it. A signal always points at a source, and a feature request gets its accounts through the signals linked to it.

| Table | Key columns | Notes |
| --- | --- | --- |
| `workspaces` | id, name, slug, api\_key\_hash, api\_key\_last4, currency (default `INR`), inbound\_token\_hash, created\_at | One per customer company. Only hashes of the API key and inbound token are stored |
| `users` | id, workspace\_id, email, name, password\_hash, role (`admin`, `member`, `customer`), account\_id | `account_id` is set only for `customer` users |
| `accounts` | id, workspace\_id, name, domain, segment, arr, owner\_user\_id, created\_at | A customer company of the workspace. `segment` is the size tier (e.g. enterprise, mid_market, smb). `arr` is yearly revenue in the workspace currency |
| `sources` | id, workspace\_id, account\_id, kind (`call`, `transcript`, `email`, `chat`, `other`), title, occurred\_at, url, body, body\_hash | Where a quote came from. `body` is the full text (max 200 KB) that quotes are checked against |
| `signals` | id, workspace\_id, account\_id, source\_id, type (`request`, `opportunity`, `risk`), title, summary, quote, priority (`high`, `medium`, `low`), tag (`V`, `A`, `C`), status (`open`, `actioned`, `dismissed`), category\_id, quote\_status (`verified`, `close_match`, `not_found`), quote\_score (0 to 1), quote\_timestamp, created\_by (`claude` or user id), created\_at | `quote` must be verbatim from the source; `quote_status` records whether it was found there. `quote_timestamp` (e.g. `00:00:40`) is the last line-start time at or before the matched quote, for call, transcript and chat sources only (`[00:00:40] Anil:`, a VTT cue, `10:42 Kabir:`); null otherwise |
| `feature_requests` | id, workspace\_id, title, description, why\_needed, urgency, classification (`blocker`, `scale_blocker`, `nice_to_have`), impact\_type, status (`new`, `planned`, `building`, `shipped`, `declined`), claude\_summary, portal\_visible, portal\_title, portal\_note, first\_mentioned\_at, status\_changed\_at, merged\_into\_id | `portal_*` fields are what customers see. `status_changed_at` is set whenever a person changes status |
| `request_evidence` | request\_id, signal\_id | Many-to-many. Accounts and mention counts come from here |
| `people` | id, workspace\_id, account\_id, name, title, deal\_role (`decides`, `pays`, `uses`, `blocks`, `unknown`) | Stakeholders |
| `person_facts` | id, person\_id, fact, detail, tag (`V`, `A`, `C`), source\_label, source\_id | The champion-coach table |
| `tasks` | id, workspace\_id, account\_id, signal\_id, title, owner\_user\_id, due\_date, status (`open`, `done`) | Action Centre |
| `signal_categories` | id, workspace\_id, name, applies\_to (`opportunity`, `risk`, `both`), status (`active`, `suggested`, `archived`), created\_by, created\_at | Per-workspace categories; unique on (workspace\_id, lower(name)) |
| `account_contacts` | id, workspace\_id, account\_id, name, email (nullable), notify | Who gets "planned" / "shipped" / "update" emails. Added by Claude (`add_contact`) or an admin (Account detail); one per account and lower(email). Email is empty when the source named the person without one: never emailed until a person adds it. No delete (outbox rows cascade from it): an admin switches `notify` off instead |
| `email_drafts` | id, workspace\_id, request\_id, contact\_id, kind (`planned`, `shipped`), subject (≤ 120), body, created\_by (`claude`), edited\_by (user id, nullable), created\_at, updated\_at | Claude's personal email drafts (migration 0008). Unique (request\_id, contact\_id, kind). Deleted once the email is queued; the outbox row keeps the text |
| `outbox_emails` | id, workspace\_id, request\_id (nullable), contact\_id (nullable), kind (`planned`, `shipped`, `update`, `digest`), to\_email, subject, body\_text, status (`queued`, `sent`, `logged`, `failed`), error, digest\_week, created\_at, sent\_at | Partial unique (request\_id, contact\_id, kind) except `update`: nobody gets the same planned or shipped email twice. Partial unique (workspace\_id, to\_email, digest\_week) for `digest`: one digest per person per week. Digest rows have no request or contact |
| `inbox_items` | id, workspace\_id, account\_id (nullable), kind (`call`, `transcript`, `email`, `other`), title, body, received\_at, status (`unprocessed`, `processed`, `ignored`), processed\_source\_id, created\_by | Calls and emails waiting for Claude |
| `activity` | id, workspace\_id, actor (`claude` or user id), action, entity, entity\_id, detail\_json, created\_at | Shows every write, like the agent log on your slide |

Derived numbers, computed in SQL, never stored: mentions per request (count of evidence), accounts per request (distinct `signals.account_id`), ARR per request (sum of `accounts.arr` over those distinct accounts), days waiting per (account, request) pair, ARR at risk, and the overview metric cards.

The `pg_trgm` extension is enabled with a GIN trigram index on `feature_requests.title` for server-side de-duplication.

## Architecture: MCP tools

Eighteen tools. Claude can read and write signals, requests, people facts, tasks, account ARR, customer contacts and the inbox, and read the waiting list, the weekly digest and a search over signals. It can never change portal visibility, request status, logins or keys, approve categories, or send emails: those stay with people.

| Tool | Inputs | Returns | Rules |
| --- | --- | --- | --- |
| `whoami` | none | Workspace name, currency, account count, open counts, unprocessed inbox count, active categories with applies\_to, the logging rules below | Claude calls this first |
| `list_accounts` | query (optional) | id, name, domain, segment, arr | Match before creating |
| `upsert_account` | name, domain, segment | account id, segment | Returns the existing id if the name or domain matches. Fills in the segment only if the account has none; never overwrites one |
| `log_source` | account\_id, kind, title, body, occurred\_at, url, inbox\_item\_id (optional) | source id | Call once per call note, transcript or email. `body` is the full text (max 200 KB). With `inbox_item_id` the body defaults to the item's text and the item is marked processed |
| `log_signal` | account\_id, source\_id, type, title, quote, summary, priority, tag, category or suggested\_category | signal id, app link, quote\_status and quote\_score, and for type `request` up to 5 similar existing requests | Refuses an empty quote or a missing source. Checks the quote against the source body; `not_found` is saved but flagged with "Quote not found in source. Copy the customer's exact words from the source and update the signal." |
| `update_signal_quote` | signal\_id, quote | quote\_status, quote\_score | Replaces the quote and checks it again |
| `find_requests` | query | id, title, similarity, mentions, accounts, arr, status (and open requests when no title is close) | For de-duplication; ranked by the same trigram similarity as below |
| `upsert_feature_request` | request\_id (to add to one) or title + description + why\_needed + urgency + classification + impact\_type, evidence\_signal\_ids, claude\_summary, confirm\_new | request id, app link, mention, account and arr counts; or possible\_duplicates | Creates or adds evidence; never sets status or portal fields. Logs one `upsert_feature_request` activity row per call (created / added\_signal\_ids / updated summary); a call held back for possible duplicates writes and logs nothing. A new title scoring >= 0.45 against an open request creates nothing and returns possible\_duplicates unless `confirm_new` is true |
| `add_person_fact` | account\_id, person\_name, person\_title, deal\_role, fact, detail, tag, source\_id | person id, fact id | Tag `A` for inference, `C` for things to confirm |
| `create_task` | account\_id, title, signal\_id, due\_date | task id, app link | Lands in Action Centre, marked "Created by Claude" (from its activity row). Owner: the workspace's first admin (an MCP key is a workspace, not a person). Without due\_date it is due in 3 days (IST) |
| `get_board` | account\_id (optional) | Top requests (arr = known ARR, arr\_not\_set), open opportunities and risks, open tasks, waiting items | Answers "What should we build next?". Open requests in the Requests page's order (known ARR, then accounts, then mentions; both use `requests.list_requests`) |
| `list_waiting` | min\_days (default 30) | Waiting (account, request) pairs: account, request, status, days, arr, last\_update, app\_url; plus count and arr (each account once) | Read only. For "Which customers are waiting on us for an update?" The app\_url opens the update email preview; a person sends it |
| `get_digest` | none | This week's digest: new requests with arr, new risks, arr\_at\_risk, top 3 requests by arr, waiting list, and the plain text | Read only. For "What happened this week?" |
| `search_signals` | terms, types, categories, segment, account\_id, since\_days (default 30, max 365), limit (default 50, max 200) | accounts (id, name, segment, arr, signal count, latest date; highest arr first) and signals (type, title, category, status, account, exact quote, quote\_status, said\_on, timestamp, source, app\_url to the highlighted source), count, more | Read only. For "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days?" Each term matches at the start of a word (Postgres `\m`, case-insensitive) in title, summary, quote or category name; any term matches. No terms = every signal in the window, for Claude to judge by meaning. The window is on the source's occurred\_at. Dismissed signals are left out; an unknown category or type is refused. Code in `app/services/search.py` |
| `set_account_arr` | account\_id, arr | account with arr | When a source states a contract value; logged in activity |
| `add_contact` | account\_id, name, contact\_email (optional) | contact id, name, contact\_email, notify, created, app\_url | When a source names a person at the customer; contact\_email only when the source shows it (never guessed). Without it the contact is saved with no email (one per account and name); a later call with the address fills it in. Returns the existing contact for the same address on that account. Sends nothing; the parameter is `contact_email` because no tool accepts an `email` argument (logins) |
| `get_request_contacts` | request\_id | request id, title, portal\_title, status, portal\_note, contacts (contact id, name, contact\_email, account, can\_draft, quotes: quote, source\_kind, said\_on), app\_url | Read-only. What Claude needs to write personal planned / shipped emails: each linked contact with the exact quotes their account gave |
| `save_email_drafts` | request\_id, kind (`planned` \| `shipped`), drafts: [{contact\_id, subject, body}] | request id, kind, saved (contact id, name, contact\_email), sent=false, note, app\_url | Stores drafts only, never sends. All or nothing: each contact must be linked to the request, have an email and not have had this email yet; subject one line ≤ 120 chars, body ≤ 2,000 chars, plain text (no HTML). Replaces that contact's unsent draft of the same kind. Activity as Claude |
| `get_inbox` | limit (default 10) | Unprocessed items: id, kind, title, account (if known), body | For "process my inbox" |
| `ignore_inbox_item` | inbox\_item\_id, reason | status | For items with no customer signal |

Every tool returns compact JSON with an `app_url`, so Claude can show a link into SignalDesk. Every write goes through `services/` and adds an `activity` row with `actor = claude`.

### Server instructions sent to Claude

```
You are logging customer signals into SignalDesk.
1. Call whoami first. Find or create the account with list_accounts / upsert_account. Name the account after the customer company in the source, with its web domain when the source shows one (e.g. from an email address), and its segment (enterprise, mid_market or smb) when the source makes it clear.
2. Call log_source once for each call note, transcript or email, with its full text in body.
3. For each signal, copy the customer's words exactly into quote. Never invent a quote or a number. SignalDesk checks every quote against the source body; if log_signal says the quote was not found, call update_signal_quote with the exact words from the source.
4. Tag V when the source states it, A when you are inferring, C when it needs confirming with the customer.
5. Give every opportunity and risk a category from the active categories whoami lists. Use an existing category whenever reasonable; pass suggested_category only when none fits. A person approves suggested categories in the app.
6. Before creating a feature request, call find_requests. If one matches, add evidence to it instead of creating a new one. Titles can be worded differently: if there is no close title match, read the open_requests it returns and judge by meaning. If upsert_feature_request returns possible_duplicates, add the evidence to one of them with request_id, or call again with confirm_new=true only if it is truly a different request.
7. You cannot publish anything to customers. Tell the user a person must switch requests to visible in the app.
8. End by summarising what you logged, with the app links.
9. When the user says "process my inbox", call get_inbox, then for each item call log_source with its inbox_item_id (the body comes from the item), log the signals as usual, and ignore_inbox_item anything that holds no customer signal.
10. When the user asks "what happened this week?", call get_digest.
11. When the user asks who is waiting on us for an update, call list_waiting. You cannot email customers; point the user to the app_url, where a person sends the update.
12. When the user asks which accounts mentioned something (for example "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days?"), call search_signals with the key words and close synonyms as terms, plus segment and since_days. If it finds little, call it again without terms and judge by meaning. Answer with each account's exact quotes, the date and the timestamp when there is one, and the app links. Never invent a quote.
13. When a source names a person at the customer, call add_contact with their name, and with contact_email only if the source shows their address (an email's From line, a signature, an attendee list). Never guess or invent an address: a contact saved without one waits for a person to add it. Adding a contact sends nothing.
14. Set ARR only with set_account_arr, and only when the source states an amount ("our contract is ₹24 lakh a year"). Never estimate revenue. Leave it unset otherwise; a person adds it in the app.
15. When asked to draft update emails, call get_request_contacts, write one short plain email per contact that refers to what they asked in their own words, then call save_email_drafts. Never claim the email was sent; tell the user to review and send it in SignalDesk.
```

## Architecture: auth, privacy and portal rules

The portal is the riskiest part, so its rules are written as tests that must pass before deploy.

### Who can do what

| Action | Claude (MCP) | Member | Admin | Customer |
| --- | --- | --- | --- | --- |
| Log sources, signals, requests, facts, tasks | Yes | Yes | Yes | No |
| Edit or dismiss signals, merge requests | No | Yes | Yes | No |
| Set request status and customer note | No | Yes | Yes | No |
| Switch portal visibility, Push all to portal | No | No | Yes | No |
| Confirm "planned" / "shipped" / "update" emails | No | No | Yes | No |
| Send the Monday digest now | No | No | Yes | No |
| Read the waiting list and the digest | Yes | Yes | Yes | No |
| Set account ARR | Only when the source states an amount (`set_account_arr`); never estimated | No | Yes | Yes (Account detail) |
| Set account segment | Only when empty (`upsert_account`) | No | Yes | No |
| Add customer contacts | Yes (email only when the source shows it) | No | Yes | No |
| Add a contact's missing email | Yes (a later source gives it) | No | Yes | No |
| Draft personal planned / shipped emails | Yes (`save_email_drafts`, drafts only) | No | Yes (edit) | Yes (edit) |
| Send customer emails, approve drafts | No | No | Yes | No |
| Switch a contact's emails off or on | No | No | Yes | No |
| Approve, rename or archive categories | No | Yes | Yes | No |
| Create logins, see the API key | No | No | Yes | No |
| See their own visible requests | No | No | No | Yes |

### Rules

1. MCP requests carry the workspace API key as a bearer token. The server hashes it and looks up the workspace. A bad key returns 401.
2. Every service function takes `workspace_id` and filters by it. No query runs without it.
3. Customer users reach only `/portal/...`. Any `/app/...` route returns 403 for them.
4. The portal query returns a request only when `portal_visible` is true and at least one linked signal belongs to the customer's `account_id`.
5. The portal shows only `portal_title` (falls back to `title`), `status`, `portal_note` and the date they first raised it. Never quotes, summaries, other accounts, signals, people or tasks.
6. Push all to portal makes visible every request in the current filtered list that has a status other than `new` and asks for confirmation first.

### Privacy tests (must pass)

- [ ] Customer of account A cannot see a visible request whose evidence is only from account B.
- [ ] Customer cannot see a request that is not visible, even by guessing its URL.
- [ ] The portal HTML contains no quote text from the seed data.
- [ ] An MCP call with workspace 1's key cannot read or write workspace 2's data.
- [ ] No MCP tool accepts a `portal_visible` or `status` argument.
- [ ] The portal shows no ARR.
- [ ] The portal shows no quote status.
- [ ] The inbound endpoint can't write to another workspace.
- [ ] The portal never shows days waiting or anything from "Waiting on us".

## Design: visual system

Copy the look of the FlytBase CS slides: a calm white page, serif page titles, small uppercase mono labels, thin-bordered cards, coloured pills only for priority and tags, and one orange accent. The layout follows your Questathon app: left menu with counts, metric cards on top.

### What the slides show, and the rule taken from each

| Seen on the slides | Rule for SignalDesk |
| --- | --- |
| "03 · HOW FLYTBASE CS WORKS NOW" in small spaced capitals | Every page has a mono eyebrow above its title: `SIGNALDESK · REQUESTS` |
| Large serif titles such as "Every growth signal, in one list" | Page titles in serif, written as a sentence, not a label |
| Orange "WHAT A CSM GETS" side labels | Orange is the only accent: section labels, the active menu item, A and C tags |
| Opportunity cards with a checkbox, HIGH / MEDIUM pill, account, text, tag chip, date, "→ Create Task" | The Signal card component, exactly that order |
| Feature request panel: chips, Description, Why they need it, Impact assessment, "Visible in Customer Portal" switch | The Request detail left column |
| Evidence (16) tab with purple avatars, "View Source", "Edit"; side panel with total mentions, accounts, first mentioned, "Push All to Portal" | The Request detail right column and sidebar |
| Dark Fact / Detail / Tag / Source table with V, A, C | The People fact table, dark variant |
| Slack agent log: one line per tool call in mono | The Activity page |

### Tokens

| Token | Value | Use |
| --- | --- | --- |
| `--bg` | #FFFFFF | Page |
| `--surface` | #FAFAF9 | Sidebar, card hover |
| `--border` | #E7E5E4 | Card and table borders, 1px |
| `--text` | #1C1917 | Body text |
| `--muted` | #78716C | Dates, captions, secondary lines |
| `--accent` | #EA580C | Orange: labels, active nav, A and C tags, primary button |
| `--high` | text #15803D on #DCFCE7 | HIGH pill |
| `--medium` | text #B45309 on #FEF3C7 | MEDIUM pill |
| `--low` | text #57534E on #F5F5F4 | LOW pill |
| `--evidence` | #8B5CF6 | Evidence avatars |
| `--evidence-tint` | #FAF5FF to #FFF7F5 gradient | Evidence panel background |
| `--dark` | #0C0A09, text #FAFAF9 | Dark fact table |
| `--link` | #2563EB | Links, switch on |

### Type

| Role | Font | Size |
| --- | --- | --- |
| Page title | Source Serif 4, regular | 32px |
| Section title | Source Serif 4 | 20px |
| Eyebrow and side labels | JetBrains Mono, uppercase, letter-spacing 0.08em | 11px |
| Body and UI | Inter | 14px, line height 1.5 |
| Captions, dates | Inter, muted | 12px, italic for captions |
| Tool names in Activity | JetBrains Mono | 13px |

### Shape and spacing

Radius 8px on cards, 999px on pills. Spacing on a 4px grid; cards use 16px padding and 12px gaps. No shadows except a 1px border; hover darkens the border. One primary button per screen, in orange.

## Design: screens and components

Eleven team screens share one shell: a 240px left menu with counts, an eyebrow, a serif title and the content. The portal uses the same tokens with no menu.

### Shell

Left menu, top to bottom: workspace name, then Overview, Inbox (n unprocessed), Requests (n), Signals (n), Accounts (n), Action Centre (n), Monday digest, Outbox, Activity, Settings. Counts sit right-aligned in muted mono. The active item has an orange left bar and orange text.

### Team screens

| Screen | Route | Title (serif) | Content |
| --- | --- | --- | --- |
| Overview | `/app` | "What your customers told you this week" | "Try it in Claude" panel (admins only, see below), 7 metric cards (Open requests, ARR behind open requests, Opportunities, Risks, ARR at risk, Verified % = share of quotes found word for word in the source, Customers waiting with the ARR involved), top 5 requests by ARR, latest 5 Activity lines |
| Inbox | `/app/inbox` | "Drop it in once, let Claude process it later" | "Add to inbox": paste text or upload .txt, .vtt or .md, pick the kind and optionally the account. Unprocessed and Processed tabs |
| Requests | `/app/requests` | "Every feature request, with the evidence behind it" | Table: title + chips, ARR (₹42L, ₹1.2Cr), accounts, mentions, urgency pill, status, portal switch. Sorted by ARR, with an option to sort by accounts. Filter by status. Push all to portal button (admin). A "Waiting on us" tab lists account, request, status, days waiting and ARR, with a "Send update" button that opens the update email preview |
| Request detail | `/app/requests/{id}` | The request title | Left: icon, chips (urgency, classification, Mentioned n×), editable Description, Why they need it, Impact assessment (urgency, classification, impact type), status select, customer note, Visible in portal switch. Middle tabs: Evidence (n) and Claude summary. Right sidebar: "₹42L ARR asking" (or "₹18L + 2 accounts not set" / "Not set" with an "Add ARR" link), total mentions, accounts, first mentioned, account list, "Customer portal: x of y requests visible", the email preview when the status is planned or shipped (one card per recipient: "Drafted by Claude", "· edited by <name>" or "Plain template", an Edit form on drafts, and a "Draft emails with Claude" copyable prompt), or the update email with `?email=update` when planned or building (admin confirms), "Possible duplicates" with Merge, merge form |
| Signals | `/app/signals` | "Every growth signal, in one list" | Tabs Opportunities and Risks. Signal cards. Bulk dismiss, and Dismiss on each card |
| Accounts | `/app/accounts` | "Your accounts" | Table: name, open requests, opportunities, risks, last signal date |
| Account detail | `/app/accounts/{id}` | Account name | ARR and segment (both typed by admins; segment suggests enterprise, mid_market, smb), Questathon-style cards, then People with the dark fact table, then Contacts (admins add one, or switch its emails off or on), then this account's signals, evidence and sources |
| Source | `/app/sources/{id}` | The source title | The full source text, with a signal's quote highlighted (`?signal=`) |
| Action Centre | `/app/tasks` | "What to do next" | Task list with owner, due date, source signal link, done checkbox, and a trash button (admins and members, after a confirm) to delete an unwanted task; the delete is logged in Activity. No MCP tool can delete a task |
| Monday digest | `/app/digest` | "Your week in SignalDesk" | 4 metric cards, the plain-text digest as it is emailed, who has had this week's digest, "Send now" (admin) |
| Outbox | `/app/outbox` | "Every email sent to customers" | Every email with its status (queued, sent, logged, failed); click one for the full email |
| Activity | `/app/activity` | "Everything Claude wrote" | One mono line per write, like the Slack agent log: time, actor ("Claude" or the person's name), tool, entity link |
| Settings | `/app/settings` | "Connect Claude" | MCP URL and masked key, 3 setup steps, inbound email URL, email sending "Live (SMTP)" or "Demo mode (logged only)", signal categories, customer logins per account, team members, Reset demo data (admin) |

### Portal screens

| Screen | Route | Content |
| --- | --- | --- |
| Login | `/portal/login` | Email and password, workspace logo and name |
| My requests | `/portal` | Title "What you asked for, and where it stands". One row per visible request: portal title, status pill, customer note, "You raised this on 12 Nov 2026" |

### Components

| Component | Parts |
| --- | --- |
| Signal card | Checkbox, priority pill, account name (bold), title, quote in muted italic (two lines, expands), category chip, tag badge, quote chip, "View source", date; on the right "→ Create task", "Edit" (title, priority, tag, category; never the quote) and "Dismiss" (one click, with a confirm) |
| Quote chip | Green "✓ Quote verified", amber "Close match", red "⚠ Not in source" |
| Evidence item | Purple avatar with account initials, account name, time ago, source title, quote, quote chip, "View source" (source text with the quote highlighted), "Edit" |
| Metric card | Mono label, serif number, muted caption |
| Pill | Priority or status; rounded, 12px, coloured per tokens |
| Chip | Grey outline, 12px: classification, source kind, Mentioned n× |
| Tag badge | V in text colour, A and C in orange, with a hover legend: "V verified · A our assumption · C ask the customer" |
| Switch | Blue when on; asks to confirm when turning a request visible |
| Dark fact table | Fact, Detail, Tag, Source columns; black background |
| Activity line | Mono time, a small icon, who ("Claude" in orange, or the person's name), action, entity link |

### Waiting on us, Monday digest and Try it in Claude

Every customer email (planned, shipped, update, and Claude's drafts) ends with the plain-text line "Sent with SignalDesk · <BASE_URL>/", the landing page link (`outbox.FOOTER`).

Landing page (`/`): after "How it works", "Ask Claude about your customers" lists the prompts in four groups (Log, Decide, Follow up, Review) under the line "Claude asks SignalDesk. SignalDesk answers from your own records, with the customer's words." Before the footer, Pricing has exactly two cards: Software ("Free and open source"; Team $10 per team member / month with renewal reports, CRM integration, issue tracker integration and a branded customer portal; "The core is free forever. Your customers' logins are always free.") and Setup and services ("We set it up with you", $150 to $200 one time, "Talk to us" mailto from `SUPPORT_EMAIL`, hidden when unset). No go-to-market plans or revenue targets on the page.

All plain SQL, dates and templates. No AI.

- **Waiting on us** (`app/services/waiting.py`). For each (account, request) pair where the account has a quote in the evidence of a planned or building request: last update = the latest delivered (sent or logged) outbox email about that request to one of that account's contacts, or `status_changed_at` if none. Days waiting = whole days since then. A pair is waiting once days >= `STALE_AFTER_DAYS` (default 30). The "update" email ("Hi {name}, a quick update on {portal_title}: it's planned / being built now. {portal_note}") can be sent again later; the preview only holds back contacts emailed in the last day. Sending it, or changing status, resets the clock. The portal never shows any of this.
- **Monday digest** (`app/services/digest.py`). Plain text for the last 7 days: new requests (with ARR), new risk signals and ARR at risk (sum of ARR over distinct accounts with an open risk signal), the top 3 open requests by ARR, and the waiting list. Sent through the outbox (kind `digest`, SMTP or logged) to every admin and member, never customers. The `/app/digest` page reads at a glance: four clickable cards (New requests → `/app/requests?days=7`, New risks and ARR at risk → `/app/signals?type=risk`, Customers waiting → `/app/requests?status=waiting`), "Top requests by revenue" as horizontal bars (bar length = known ARR; right side "₹51L · 3 accounts", or "ARR not set · N accounts"), "New risks this week" rows (account, risk, priority pill), "Waiting on us" rows (account, request, days, Send update; "Nobody is waiting." when empty), the plain-text email in a closed "See the email we'll send" disclosure, and the side card with the schedule note and Send now. `POST /cron/digest/<token>` (the workspace inbound token, `DEMO_INBOUND_TOKEN`; 401 otherwise) is called by `.github/workflows/monday-digest.yml` every Monday at 03:30 UTC (09:00 IST) with the `SIGNALDESK_URL` variable and the `DIGEST_CRON_TOKEN` secret. The week is the Monday (IST) it falls in; a second call that week sends nothing.
- **Try it in Claude** (Overview, admins only): four prompts with copy buttons ("Paste samples/call_note.txt and say: Log the signals from this in SignalDesk.", "What should we build next?", "Which customers are waiting on us for an update?", "Create a task to follow up with Zippy Rides.") and "Download sample files" (`/samples.zip`, the three files in `samples/`). Dismissing it records an activity row for that admin; Reset demo data rebuilds the workspace, so it shows again.

Empty states say what to do in Claude, for example: "No signals yet. In Claude, paste a call note and say: Log the signals from this in SignalDesk."

## Demo data and flow

The demo workspace is Northwind Spend, a made-up spend-management platform (corporate cards, expense reports, vendor payments) for Indian companies. **The live demo starts empty**, like a real customer's workspace: Claude creates the accounts, signals, requests, people and contacts from the calls, transcripts and emails it is given. Three sample inputs all mention the same need, so the demo shows de-duplication live.

### Empty start (`scripts/seed.py`: `seed_from_env`, used by `python -m scripts.seed`, the Render start command and Settings → Reset demo data)

| Item | Values |
| --- | --- |
| Workspace | Northwind Spend (currency INR) |
| Team login | admin@northwind.demo (admin), liam@northwind.demo (member) / DEMO_ADMIN_PASSWORD, or a password printed by the seed script |
| Categories | expansion, upsell, contract, integration (opportunity); competitor, adoption (risk); all active |
| Keys | DEMO\_WORKSPACE\_KEY (connector) and DEMO\_INBOUND\_TOKEN (POST /inbound/<token>); only hashes stored |
| Inbox | 2 unprocessed items with no account yet: a Tunebox Audio call note asking for a weekly Excel file, and a Deskhive Coworking email about card adoption |
| Everything else | Empty: no accounts, signals, requests, people, contacts or customer logins |

Customer logins: once Claude has created an account, an admin adds a login for it in Settings (e.g. ops@zippyrides.demo for Zippy Rides).

**Demo auto-fill** (`scripts/demo_accounts.py`, demo workspace only): when Claude creates one of the five demo customers (matched by exact company name only; a domain alone never matches), the app sets its ARR and tier and logs a `demo_autofill` activity row. Zippy Rides ₹18L mid\_market, Kestrel Health ₹24L enterprise, Lumen Jewels ₹9L smb, Tunebox Audio ₹12L mid\_market, Deskhive Coworking ₹15L enterprise. So the Excel export request shows ₹51L once the three samples are logged. Any other account (or workspace) gets ARR from `set_account_arr` or a person on Account detail.

**Unknown revenue and missing contacts.** Evaluators log their own transcripts with companies the demo map does not know.

- ARR unknown is not ₹0: an account with no ARR stores NULL and shows "Not set" with an "Add ARR" link (admins and members) on the Requests list, Request detail, Accounts and Account detail. Clearing the field sets it back to NULL.
- A request's ARR is the sum of KNOWN ARR over its distinct accounts (`requests.arr_parts` returns the sum and how many accounts have none). It shows "₹18L + 2 accounts not set" when some are missing and "Not set" when all are; MCP replies carry `arr` and `arr_not_set`.
- The Requests list ranks by known ARR, then by number of accounts, then mentions. When any account has no ARR, a banner says "N accounts have no revenue yet. Add it to rank requests by money." and links to Accounts filtered to "ARR not set" (`/app/accounts?arr=missing`).
- Claude sets ARR only through `set_account_arr` and only when the source states an amount. The server instructions say "Never estimate revenue."
- A transcript that names a person without an email gives a contact with no email (migration 0007 makes `account_contacts.email` nullable; one such contact per account and name). The email preview lists them as "Ravi (Acme Corp): no email, add one", with an inline field for admins; they are never emailed until an address is added. A later `add_contact` with the address fills it in on the same contact. Claude never invents an email.

### Sample data (automated tests only: `seed(sample_data=True)`)

Never shown in the live app. The tests use it so every feature has data to check.

| Item | Values |
| --- | --- |
| Accounts | The five demo customers from `scripts/demo_accounts.py`, with the same ARR and tier as the auto-fill above. `segment` holds the tier |
| Customer login | ops@zippyrides.demo, linked to Zippy Rides (password passed in by the test) |
| Existing requests | "Auto-map GL codes on card spends" (Zippy Rides and Deskhive Coworking, planned 34 days before the seed runs with no email since, so both accounts show 34 days under Waiting on us; visible, note "Planned for January. Your accountant will no longer type GL codes by hand."), "Slack alerts for declined cards" (Tunebox Audio, new, hidden) |
| Existing signals | 4 opportunities, 2 risks, with quotes |
| Existing people | Dr. Anil Rao (Head of Operations, decides) and Meera Iyer (Finance Controller, uses) at Kestrel Health, with 5 facts tagged V, A, C |
| ARR | Zippy Rides ₹18L, Kestrel Health ₹24L, Lumen Jewels ₹9L, Tunebox Audio ₹12L, Deskhive Coworking ₹15L |
| Sources | Every seeded source has its full text, so every seeded quote is verified |
| Contacts | One per account with notify on: ops@zippyrides.demo, finance@kestrelhealth.demo, priya.nair@lumenjewels.demo, kabir@tunebox.demo, finance@deskhive.demo |
| Inbox | 2 unprocessed items: a Tunebox Audio call note asking for a weekly Excel file, and a Deskhive email about card adoption |

### Sample inputs (`samples/`)

| File | Account | Contains |
| --- | --- | --- |
| `call_note.txt` | Zippy Rides | "Our finance team rebuilds the expense report in Excel every Monday. Can it just land in our inbox?"; needs cards for 2 new city teams (opportunity) |
| `transcript.txt` | Kestrel Health | "We export card spends to Excel by hand every week before month-end close."; "The CFO signs off anything above ten lakh." (person fact) |
| `email.txt` | Lumen Jewels | "Is a scheduled Excel export of expense reports on your roadmap?"; matters for renewal |

Put the email in a test Gmail inbox for the live connector demo, and keep `email.txt` as a backup to paste.

### Demo flow (2 minutes, from Reset demo data)

1. In Claude: "Log the signals from these in SignalDesk", with the call note pasted, the transcript uploaded and the email pasted (or in a test Gmail inbox). Claude creates the three accounts (ARR and tier fill in automatically), logs the signals (each ✓ Quote verified), creates "Scheduled Excel export of expense reports" from the first and adds the other two as evidence, and saves Rohan Mehta, Dr. Anil Rao, Meera Iyer and Priya Nair as contacts from the email addresses in their samples.
2. Requests shows the Excel export request: 3 accounts, ₹51L. Show that the server caught a duplicate title (possible\_duplicates in Claude's tool result, and the Possible duplicates box on the request).
3. In Claude: "Process my SignalDesk inbox". The Tunebox Audio call joins the Excel request (4 accounts, ₹63L); the Deskhive email becomes an adoption risk on an enterprise account.
4. Ask Claude a cross-account question, e.g. "Which enterprise accounts mentioned stalled onboarding in the last 30 days? Show the quotes." It answers with exact quotes, dates and call timestamps.
5. In the app, set the request to Shipped, preview the email to the account contacts, confirm, and open the Outbox.
6. In Settings, add a customer login for Zippy Rides (ops@zippyrides.demo), switch the request to visible, and log in at the portal in an incognito window: they see it shipped, with no ARR and no quotes, and nothing about the other accounts.
7. In Claude: "What happened this week?" Claude calls get\_digest. "Which customers are waiting on us for an update?" fills in once a planned or building request has gone 30 days without an email.

## Claude Code prompt

Export this doc as Markdown into `docs/SPEC.md` of an empty repo, then paste the prompt below into Claude Code. It builds in five phases and stops after each one, so you can check it before it goes on.

### Before you start

1. Create an empty GitHub repo `signaldesk` and open it in Claude Code.
2. Export this doc as Markdown and save it as `docs/SPEC.md`.
3. Create a free Neon Postgres database and keep its connection string ready.

### The prompt

```
You are building SignalDesk from scratch. The full spec is in docs/SPEC.md. Read all of it before writing any code, and follow it exactly. If the spec and your instinct disagree, the spec wins; if the spec is unclear, ask me.

What SignalDesk is: one Python service that serves (1) an MCP server at /mcp that a team's own Claude connects to as a custom connector, (2) a team web app at /app, and (3) a customer portal at /portal. Claude reads calls, transcripts and emails and writes signals in through MCP tools. The app stores them, lets people edit them, and shows each customer only their own visible requests.

Hard rules:
- No AI inside. Do not add OpenAI, Anthropic or any model SDK, key or API call. The "Claude summary" field is text Claude sends through MCP.
- Stack: Python 3.12, FastAPI, the official MCP Python SDK (FastMCP) over streamable HTTP mounted at /mcp, SQLAlchemy 2 + Alembic, Postgres, Jinja2 + HTMX + Tailwind. One service.
- Before writing MCP code, check the current MCP Python SDK docs for how to mount a streamable HTTP server inside FastAPI and how to read the Authorization header. Do not guess the API.
- MCP tools and web routes both call app/services/. Every service function takes workspace_id. Every write adds an activity row.
- No MCP tool may change portal_visible, request status, users or keys.
- Follow the design section exactly: tokens, fonts (Source Serif 4, Inter, JetBrains Mono), mono eyebrows, serif titles, orange accent, pills, the signal card and evidence item layouts.

First, create CLAUDE.md that summarises these rules and the repo layout from the spec, so future sessions follow them.

Build in phases. After each phase, run the tests, show me what you built and how to try it, then stop and wait for me to say "next".

Phase 1. Project skeleton, config, models for every table in the data model, Alembic migration, seed script with the Northwind Spend demo data and the three sample files in samples/. Tests: seed runs twice without errors.

Phase 2. Services and the MCP server with all its tools (14 after the trust features), the server instructions text, and bearer API-key auth. Tests: every tool, de-duplication via find_requests, log_signal refusing an empty quote, workspace isolation. Give me the exact steps to connect it to Claude as a custom connector using an ngrok or similar HTTPS tunnel.

Phase 3. Team web app: login, shell with left menu and counts, Overview, Requests, Request detail with evidence and the portal switch, Signals, Accounts, Account detail with the dark fact table, Action Centre, Activity, Settings. HTMX for inline edits, merge, dismiss, create task.

Phase 4. Customer portal: login and My requests. Write the five privacy tests from the spec first, then make them pass.

Phase 5. Deployment: render.yaml, a start command that runs migrations, a README with the live URL placeholders, test logins, the MCP URL, and 3-step Claude setup. Check that the app never prints the API key except once in Settings.

Keep code plain and well commented. Prefer small functions. Do not add features that are not in the spec.
```

### Prompts for later sessions

| When | Prompt |
| --- | --- |
| Something looks off from the slides | "Compare the Request detail screen with the design section of docs/SPEC.md and fix every difference." |
| Before deploying | "Run all tests, then grep the repo for openai, anthropic and api\_key and tell me every hit." |
| Before recording | "Reset the database, run the seed, and walk me through the demo flow in docs/SPEC.md step by step." |
