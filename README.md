<div align="center">

# SignalDesk

**Your customers already told you what to build. SignalDesk makes sure you heard it.**

Claude reads your calls, transcripts and emails and logs every feature request, upsell and churn risk into one shared board, each one backed by the customer's exact words and checked against the source.

![MCP](https://img.shields.io/badge/MCP-14_tools-EA580C)
![No AI inside](https://img.shields.io/badge/AI_inside-none-1C1917)
![Python](https://img.shields.io/badge/Python-3.12-2563EB)
![FastAPI](https://img.shields.io/badge/FastAPI-HTMX-15803D)
![Postgres](https://img.shields.io/badge/Postgres-pg__trgm-8B5CF6)

[**Live app**](#-for-evaluators) · [**Demo video**](#-for-evaluators) · [**Connect Claude**](#-connect-claude-in-3-steps) · [**MCP tools**](#-mcp-tools) · [**User guide**](#-user-guide)

</div>

---

### ❌ Without SignalDesk

- A customer asks for something on a call. It lives in one CSM's notes and is forgotten by Friday.
- Twelve accounts ask for the same feature in twelve different words, and nobody adds them up.
- An AI summary says "the customer wants Excel exports", but nobody can show where they said it.
- The customer never hears back, so they ask again on the renewal call, annoyed.

### ✅ With SignalDesk

- You paste a call note into Claude and say **"Log the signals from this in SignalDesk."** Requests, opportunities and risks appear in the app in seconds.
- Every signal carries a **verbatim quote**, and SignalDesk checks it against the source text: **✓ Quote verified**, **Close match**, or **⚠ Not in source**.
- The same request from three accounts becomes **one request with three pieces of evidence**, ranked by the **ARR asking for it** (₹51L).
- When you ship it, an admin confirms an email and the customer sees **"Shipped"** in their own private portal. They see no quotes, no revenue and no other customers.

> **No AI inside.** SignalDesk holds no model SDK, key or API call. Claude runs in *your own* Claude account and talks to SignalDesk only through MCP tools. Quote checking, duplicate detection and revenue weighting are plain Python and SQL.

---

## 📋 For evaluators

| | |
| --- | --- |
| **Demo video** | `<DEMO_VIDEO_URL>` (5-minute walkthrough) |
| **Website** | `<LIVE_URL>/` (what SignalDesk does, with links to the team app and the customer portal; no logins or keys) |
| **Live application** | `<LIVE_URL>/app` (team app) · `<LIVE_URL>/portal/login` (customer portal) |
| **MCP server** | `<LIVE_URL>/mcp/k/<DEMO_WORKSPACE_KEY>` (No sign-in) · `<LIVE_URL>/mcp` (API key sign-in) |
| **MCP setup** | [Connect Claude in 3 steps](#-connect-claude-in-3-steps), then [try the 2-minute demo](#-the-2-minute-demo) |

### Demo credentials

All accounts are demo accounts in **Northwind Spend**, a made-up spend-management company (corporate cards, expense reports) with five fictional customers.

| Who | Log in at | Email | Password | What they can do |
| --- | --- | --- | --- | --- |
| **Team admin** | `/app/login` | `admin@northwind.demo` | `<DEMO_ADMIN_PASSWORD>` | Everything, including portal visibility, emails, customer logins and Reset demo data |
| **Team member** | `/app/login` | `liam@northwind.demo` | same as admin | Edit signals and requests; cannot publish to customers |
| **Customer** (Zippy Rides) | `/portal/login` | `ops@zippyrides.demo` | `<DEMO_CUSTOMER_PASSWORD>` | Sees only Zippy Rides' visible requests |

> To start from a clean slate at any time, log in as the admin and open **Settings → Demo data → Reset demo data**.

---

## 🔌 Connect Claude in 3 steps

SignalDesk is a remote MCP server over streamable HTTP. A workspace key identifies your workspace, and you can send it either way:

| Option | URL | When to use it |
| --- | --- | --- |
| **No sign-in** (simplest) | `<LIVE_URL>/mcp/k/<workspace key>` | Paste one URL and you're done |
| **API key** | `<LIVE_URL>/mcp` with header `Authorization: Bearer <workspace key>` | Keeps the key out of the URL |

Both reach the same workspace, and an unknown key gets `401`.

### Claude (web or desktop)

1. Open **Settings → Connectors → Add custom connector**.
2. Name it **SignalDesk** and paste the **No sign-in** URL. Or paste `<LIVE_URL>/mcp`, choose **API key** sign-in, and paste the key.
3. In a new chat, switch the **SignalDesk** connector on from the tools menu, and ask: *"What's in my SignalDesk workspace?"*

> On a Claude Team or Enterprise plan, an organization owner may need to add the connector. Claude Code (below) needs no admin.

### Claude Code

```bash
claude mcp add --scope user --transport http signaldesk <LIVE_URL>/mcp \
  --header "Authorization: Bearer <workspace key>"
claude mcp list        # should show: signaldesk ... ✔ Connected
```

Start a new Claude Code session and type `/mcp` to see the 14 SignalDesk tools.

### Running locally

Claude Code can talk to `http://127.0.0.1:8010/mcp` directly, so you don't need a tunnel ([run it locally](#-run-it-locally)). Claude on the web needs HTTPS, so expose the local app with `ngrok http 127.0.0.1:8010` and use the ngrok URL.

---

## 🎬 The 2-minute demo

The repo ships three sample inputs in [`samples/`](samples/). They come from three different customers, and each asks for the **same thing in different words**.

**1. Log three conversations.** In Claude, paste [`samples/call_note.txt`](samples/call_note.txt) and say:

```
Log the signals from this in SignalDesk.
```

Then do the same with [`samples/transcript.txt`](samples/transcript.txt) and [`samples/email.txt`](samples/email.txt). Each signal comes back **✓ Quote verified**.

**2. See one request, not three.** Open **Requests**. You'll see *"Scheduled Excel export of expense reports: 3 accounts · ₹51L ARR"*. If Claude tried to create it twice, the server held the duplicate back and pointed Claude at the existing request.

**3. Process the inbox.** In Claude:

```
Process my SignalDesk inbox.
```

A queued Tunebox Audio call note adds a **4th account** (₹63L ARR).

**4. Close the loop.** Open the request, set **Status → Shipped**, write a **Note for customers**, and switch **Visible in customer portal** on. The *Email customers* box previews the email to `ops@zippyrides.demo`. Click **Confirm and send**, then open **Outbox**.

**5. Be the customer.** In a private window, log in at `/portal/login` as `ops@zippyrides.demo`. Zippy Rides sees the request as *Shipped* with your note. There are no quotes, no ARR, and nothing about Kestrel Health, Lumen Jewels or Tunebox Audio.

---

## 💬 What to ask Claude

Copy any of these into Claude with the SignalDesk connector on.

| You say | Claude does |
| --- | --- |
| *"Log the signals from this in SignalDesk."* + a pasted note | `whoami` → `list_accounts` → `log_source` → `log_signal` → `find_requests` → `upsert_feature_request`, then replies with app links |
| *"Process my SignalDesk inbox."* | `get_inbox`, then a `log_source` (linked to the item) and signals for each item, and `ignore_inbox_item` for noise |
| *"Show my SignalDesk board."* | `get_board`: top requests by ARR, open opportunities and risks, open tasks |
| *"How many accounts are asking for Excel exports, and how much ARR?"* | `find_requests` → counts and ARR |
| *"What do we know about Kestrel Health's decision makers?"* | `get_board` for the account. The people facts are in the app's dark fact table |
| *"Kestrel's contract is ₹24 lakh a year. Update it."* | `set_account_arr` |
| *"Create a task to call Lumen about the free-plan offer by Friday."* | `create_task`, which lands in the Action Centre |
| *"That quote isn't exact. Fix it with the words from the email."* | `update_signal_quote`, which checks the quote again |

---

## 📖 User guide

SignalDesk has four kinds of user. Here's what each one does and where.

| Who | Works in | Main job |
| --- | --- | --- |
| **CSM** (team member) | Claude, then the app | Turn calls and emails into signals without retyping them |
| **Product lead** | The app | See which requests matter most, by revenue and accounts, with proof |
| **Admin** | The app | Connect Claude, choose what customers see, confirm emails, manage logins and categories |
| **Customer contact** | The portal | See what happened to the requests they raised |

### User flows

**CSM: from a call to the board**
1. Paste the call note into Claude (or drop it in the **Inbox** for later) and ask Claude to log it.
2. Claude logs the source with its full text, then each signal with an exact quote, a priority, a V/A/C tag and a category.
3. In **Signals**, fix anything Claude got wrong: **Edit** changes the title, priority, tag or category (the quote stays locked), **Dismiss selected** removes noise, and **→ Create task** turns an opportunity or risk into a task in one click.

**Product lead: deciding what to build**
1. **Requests** is sorted by **ARR asking** (or switch to **Accounts**). Filter by status, or search.
2. Open a request to read every quote with its account, source and date. **View source** shows the full call note with the quote highlighted.
3. Set the **Status** (New → Planned → Building → Shipped, or Declined), edit the description and impact, and merge duplicates.

**Admin: telling customers**
1. On a request, write a **Note for customers** and an optional **Title customers see**.
2. Flip **Visible in customer portal** (it asks you to confirm), or use **Push all to portal** on the Requests list for every non-*New* request in the current filter.
3. When the status is *Planned* or *Shipped*, the **Email customers** box previews who gets what. **Confirm and send** queues one email per contact, and nobody gets the same email twice.

**Customer: checking in**
1. Log in at `/portal/login`.
2. See *"What you asked for, and where it stands"*: title, status, the team's note, and "You raised this on…".

### The app, screen by screen

| Screen | What's there |
| --- | --- |
| **Overview** | Five metric cards: Open requests, **ARR behind open requests**, Opportunities, Risks, and **Verified %** (quotes found word for word in their source). Also the top 5 requests by ARR and the latest Claude activity |
| **Inbox** | **Add to inbox**: paste text or upload `.txt`, `.vtt` or `.md`, pick the kind and optionally the account. *Unprocessed* and *Processed* tabs. The left menu shows the unprocessed count |
| **Requests** | Table with ARR, accounts, mentions, urgency, status and a portal switch per row. Status tabs, search, sort by ARR or Accounts, **Push all to portal** (admin) |
| **Request detail** | Left: editable description, why they need it, urgency, classification, impact type, status, customer note, customer title, portal switch. Middle: **Evidence (n)** (every quote with its quote chip, *View source* and *Edit*), a **Claude summary** tab, and CSV export. Right: ARR asking, mentions, accounts, first mentioned, the **Email customers** preview, **Possible duplicates** with *Merge into this request*, and a manual merge form |
| **Signals** | *Opportunities* and *Risks* tabs, filter by category, signal cards (priority, account, title, quote, category chip, V/A/C tag, quote chip, View source, date, → Create task, Edit), Dismiss selected |
| **Accounts** | Every account with open requests, opportunities, risks and last signal date |
| **Account detail** | ARR (admins can edit), metric cards, **People** with the dark fact table (Fact · Detail · Tag · Source), this account's signals, the requests it backs with its quotes, and its sources |
| **Source** | The full call note, transcript or email, with the selected quote highlighted |
| **Action Centre** | Tasks with a done checkbox, an owner picker, the due date and a link to the signal they came from |
| **Outbox** | Every customer email with its status: *queued*, *sent*, *logged* (demo mode) or *failed*. Click one to read the full email |
| **Activity** | One line per write, grouped by day: Claude's tool calls and your team's edits |
| **Settings** | Connect Claude, inbound email, customer emails, signal categories, customer logins, team, demo data. See below |

### Tags and quote chips

| Mark | Meaning |
| --- | --- |
| **V** | Verified: the source states it |
| **A** (orange) | Our assumption: Claude inferred it |
| **C** (orange) | Confirm with the customer |
| **✓ Quote verified** (green) | The quote appears word for word in the source (case, spacing and curly quotes don't matter) |
| **Close match** (amber) | 90% or more similar to a passage in the source. *View source* highlights the passage |
| **⚠ Not in source** (red) | Not found in the source. Claude is told to fix it with `update_signal_quote` |

### ⚙️ Settings, in detail

Open **Settings** from the left menu. Members can see most of it; the admin-only parts are marked.

**Connect Claude** *(admin)*
- **Connector URL (API key sign-in):** `<LIVE_URL>/mcp`, with a **Copy** button.
- **Connector URL (no sign-in):** shown masked, e.g. `…/mcp/k/••••••••pp2U`. Only the last four characters of the key are ever stored in clear, so the full key is never displayed. It's in your setup instructions.
- **Status:** *Connected* with the time of Claude's last write, or *Not connected yet*.
- **Three steps:** how to add the connector in Claude.

**Inbound email.** Forward emails into the Inbox from any mail forwarder or Zapier:

```bash
curl -X POST <LIVE_URL>/inbound/<inbound token> \
  -H "Content-Type: application/json" \
  -d '{"from": "Priya Nair <priya.nair@lumenjewels.demo>",
       "subject": "Card limits for festive season",
       "text": "Can we raise card limits for store managers in October?",
       "received_at": "2026-12-11T09:30:00Z"}'
```

The sender's email domain is matched to an account (here Lumen Jewels). A bad token gets `401`, and bodies over 200 KB get `413`.

**Customer emails.** Shows **Live (SMTP)** when `SMTP_*` settings exist, or **Demo mode (logged only)**, where emails appear in the Outbox without being sent.

**Signal categories.** Every workspace has its own categories for opportunities and risks; Northwind Spend uses *expansion, upsell, contract, integration, competitor, adoption*. This is how you control what Claude can file signals under:
- **Add:** type a name, choose *Opportunities*, *Risks* or *Both*, and click **Add**. Claude can use it right away; it shows up in `whoami`.
- **Rename:** edit the name in its row and click **Rename**. Signals keep their category.
- **Archive:** Claude stops using the category. Old signals keep the label. **Restore** brings it back.
- **Approve or reject Claude's suggestions:** when nothing fits, Claude may *suggest* a category (e.g. *renewal*). It appears at the top, highlighted, marked **SUGGESTED BY CLAUDE**. **Approve** makes it active; **Reject** archives it.
- Claude can never approve, rename or archive categories. Only people can.

**Customer portal logins** *(admin)*: **Create login** takes an account, contact email, name and a password of 8+ characters. That customer will see only their account's visible requests.

**Team:** everyone on the team and their role.

**Demo data** *(admin)*: **Reset demo data** puts Northwind Spend back to its starting state and logs everyone out.

---

## 🧰 MCP tools

### Quick reference

| Tool | Best for | Returns |
| --- | --- | --- |
| `whoami` | Starting every session | Workspace, currency, counts, inbox count, active categories, the logging rules |
| `list_accounts` | Finding an account before creating one | id, name, domain, ARR |
| `upsert_account` | Adding a new customer safely | Account id (the existing one if the name or domain matches) |
| `set_account_arr` | Recording a contract value | The account with its ARR |
| `log_source` | Each call note, transcript or email (or inbox item) | Source id |
| `log_signal` | Each request, opportunity or risk, with its quote | Signal id, **quote_status**, similar requests |
| `update_signal_quote` | Fixing a quote that wasn't found in the source | The new quote_status |
| `find_requests` | Checking for an existing request before creating one | Matches ranked by similarity, with accounts and ARR |
| `upsert_feature_request` | Creating a request or adding evidence to one | Request id, mentions, accounts, ARR, or **possible_duplicates** |
| `add_person_fact` | Stakeholder intel for the fact table | Person id, fact id |
| `create_task` | Follow-ups for the Action Centre | Task id |
| `get_board` | "What's hot?" for the workspace or one account | Top requests by ARR, opportunities, risks, tasks |
| `get_inbox` | Processing queued calls and emails | Unprocessed items with their full text |
| `ignore_inbox_item` | Clearing items with no customer signal | The item's status |

Every tool returns compact JSON with an `app_url`, so Claude can link you straight into SignalDesk. Every write appears in **Activity** with the tool name.

### Tool reference

`*` = required.

#### `whoami`
Call first in every session. **Returns** the workspace name and `currency` (INR); counts of accounts, open requests, opportunities, risks, tasks and unprocessed inbox items; the **active categories** with what each applies to; and the logging rules.

#### `list_accounts`
`query`: optional text matched against name and domain. **Returns** `id, name, domain, arr`.
> *"Is Zippy Rides already in SignalDesk?"*

#### `upsert_account`
`name*`, `domain`, `segment`. Returns the **existing** account if the name (any case) or domain matches; otherwise creates one.

#### `set_account_arr`
`account_id*`, `arr*` (whole rupees per year, e.g. `2400000` = ₹24L). Logged in Activity.
> *"Kestrel Health's contract is ₹24 lakh a year."*

#### `log_source`
`account_id*`, `kind*` (`call` · `transcript` · `email` · `chat` · `other`), `title*`, `body` (the **full text**, up to 200 KB; quotes are checked against it), `occurred_at` (ISO date), `url`, `inbox_item_id`.
With `inbox_item_id`, the body defaults to the inbox item's text, and the item is marked *processed* and linked to the new source.

#### `log_signal`
`account_id*`, `source_id*`, `type*` (`request` · `opportunity` · `risk`), `title*`, `quote*` (the customer's exact words), `summary`, `priority` (`high` · `medium`* · `low`), `tag` (`V`* · `A` · `C`), `category`, `suggested_category`.
- Refuses an empty quote or a missing source.
- Opportunities and risks need an **active** `category` that fits their type (any letter case). If none fits, pass `suggested_category`; a person approves it in Settings.
- **Returns** the signal id, `quote_status` and `quote_score`. For a `request`, it also returns up to 5 similar existing requests (or the open requests, when no title is close).
- When the quote isn't in the source, the response says: *"Quote not found in source. Copy the customer's exact words from the source and update the signal."*

#### `update_signal_quote`
`signal_id*`, `quote*`. Replaces the quote and checks it against the source again.

#### `find_requests`
`query*`. Ranked by Postgres trigram similarity. **Returns** `id, title, similarity, mentions, accounts, arr, status` for each match.
> *"Has anyone else asked for Excel exports?"*

#### `upsert_feature_request`
Either `request_id` (add evidence to an existing request) or `title` plus optional `description`, `why_needed`, `urgency`, `classification` (`blocker` · `scale_blocker` · `nice_to_have`) and `impact_type`. Also: `evidence_signal_ids`, `claude_summary`, `confirm_new`.
- **Server-side de-duplication:** if an open request's title is 45% or more similar, nothing is created. Claude gets `possible_duplicates` (id, title, similarity, accounts, ARR) and is told to add the evidence to one of them, or to call again with `confirm_new=true` if it's truly different.
- Never sets status or anything customers see.

#### `add_person_fact`
`account_id*`, `person_name*`, `fact*`, `person_title`, `deal_role` (`decides` · `pays` · `uses` · `blocks` · `unknown`), `detail`, `tag`, `source_id`. The person is matched by name, ignoring Dr./Mr./Ms., so "Anil Rao" finds "Dr. Anil Rao".
> *"The CFO signs off anything above ten lakh."* becomes a **V** fact on Dr. Anil Rao.

#### `create_task`
`account_id*`, `title*`, `signal_id`, `due_date` (ISO date). Lands in the **Action Centre**.

#### `get_board`
`account_id`: optional; leave it out for the whole workspace. **Returns** top requests (by ARR, with accounts and mentions), open opportunities and risks, and open tasks.

#### `get_inbox`
`limit` (default 10). **Returns** unprocessed items, oldest first: `id, kind, title, account, received_at, body`.

#### `ignore_inbox_item`
`inbox_item_id*`, `reason*`. Marks the item *ignored* and records the reason in Activity.

### What Claude can't do

These stay with people, by design and by test:

- Change **portal visibility** or **request status**. No tool takes a `status` or `portal_visible` argument.
- Send customer **emails**.
- Approve, rename or archive **categories**.
- Create **logins** or see **keys**.
- Read or write **another workspace's** data.

---

## 🔒 Privacy and trust

- **Workspace isolation:** every query filters by `workspace_id`. A key, an inbound token or a login only ever reaches its own workspace.
- **Portal rules:** a customer sees a request only if it's switched visible **and** at least one quote behind it came from their own account. They see the title, status, note and date, and never quotes, summaries, ARR, quote status, other accounts, people or tasks. Customers get `403` on every `/app` page.
- **Keys:** only SHA-256 hashes of the workspace key and inbound token are stored.
- **Every write is logged** in Activity, by Claude or by a person.
- **Tests:** these rules are covered by tests that run before deploy (`tests/test_phase4_privacy.py`).

---

## 🏗️ Architecture

One Python service, one Postgres database, one deploy.

```
 Your Claude ───MCP (streamable HTTP)───▶ /mcp            ┐
 Your team ─────browser─────────────────▶ /app            ├──▶ app/services/ ──▶ Postgres (Neon)
 Your customers ─browser────────────────▶ /portal         │      (every write → activity)
 Mail forwarder ─JSON───────────────────▶ /inbound/<token>┘
```

| Layer | Choice |
| --- | --- |
| Web | FastAPI, Jinja2, HTMX for in-place edits, Tailwind (built CSS committed, no Node at deploy) |
| MCP | Official MCP Python SDK v2 (`MCPServer`, formerly FastMCP), streamable HTTP, stateless, JSON responses |
| Data | SQLAlchemy 2 + Alembic on Postgres, with `pg_trgm` for duplicate detection |
| Auth | MCP: bearer key or secret-path key (hash lookup). Web: signed session cookie, bcrypt, roles admin / member / customer |
| Email | Python `smtplib` in a background task, or logged only (demo mode) |

The core rule: **MCP tools and web routes both call `app/services/`**, so the same validation and activity logging apply whether Claude or a person makes the change.

```
app/
  main.py          app entry: /mcp dispatch, routers, sessions
  mcp_server.py    the 16 tools and Claude's instructions
  services/        signals, requests, accounts, tasks, activity, categories, users,
                   workspace, quotes, outbox, inbox
  routes/          team.py (/app), htmx.py (/app/x edits), portal.py, inbound.py
  templates/       base, components, team, portal
migrations/        Alembic 0001 → 0003
scripts/seed.py    the Northwind Spend demo
samples/           three demo inputs
tests/             135 tests
docs/SPEC.md       the full product spec
```

---

## 💻 Run it locally

You need Python 3.12 and a Postgres database (the project uses [Neon](https://neon.tech)).

```bash
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                 # macOS/Linux: cp .env.example .env
```

Fill in `.env`:

| Variable | What it is |
| --- | --- |
| `DATABASE_URL` | Postgres connection string |
| `TEST_DATABASE_URL` | A **separate** database for tests (they drop every table) |
| `SECRET_KEY` | Random 32+ characters for session cookies |
| `BASE_URL` | Where the app runs, e.g. `http://127.0.0.1:8010` |
| `DEMO_WORKSPACE_KEY`, `DEMO_INBOUND_TOKEN` | The MCP key and inbound token (only hashes are stored) |
| `DEMO_ADMIN_PASSWORD`, `DEMO_CUSTOMER_PASSWORD` | Demo login passwords |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional. Without them, emails are logged only |

Any unset `DEMO_*` value is generated and printed once by the seed. Then:

```bash
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --host 127.0.0.1 --port 8010 --proxy-headers
```

Open **http://127.0.0.1:8010/app**, and connect Claude Code to the local server:

```bash
claude mcp add --scope user --transport http signaldesk http://127.0.0.1:8010/mcp \
  --header "Authorization: Bearer <DEMO_WORKSPACE_KEY>"
```

After changing templates, rebuild the CSS: `npm install` once, then `npm run build:css`.

## 🧪 Tests

```bash
pytest        # 135 tests; needs TEST_DATABASE_URL
```

The suite covers:

- both MCP auth methods and every tool;
- quote verification, including a 250 KB body;
- duplicate detection, ARR weighting, emails (including a fake SMTP server) and the inbox endpoint;
- the web app's roles and edits;
- every portal privacy rule;
- an end-to-end run of the demo flow.

## 🚀 Deploy (Render)

1. Push to GitHub. In Render, go to **New → Blueprint** and pick the repo. [`render.yaml`](render.yaml) creates the web service. Its start command:
   - migrates the database;
   - seeds the demo only if it's missing (restarts never wipe data);
   - serves. The health check is `/healthz`.
2. Paste the values Render asks for from your `.env`. Set `BASE_URL` to the Render URL.
3. **Keep it awake.** The free instance sleeps after 15 idle minutes, and the first request then takes about 50 seconds, which can make Claude's connector time out.
   - Add a free [UptimeRobot](https://uptimerobot.com) monitor on `<LIVE_URL>/healthz` every 5 minutes.
   - Optionally, set the GitHub repository variable `SIGNALDESK_URL`, so [`.github/workflows/keepalive.yml`](.github/workflows/keepalive.yml) pings it too.

---

## ❓ Troubleshooting

| Problem | Fix |
| --- | --- |
| Claude says the connector failed or timed out | Open `<LIVE_URL>/healthz` first. If the free instance was asleep, it takes about 50 s to wake. Then retry |
| `401 Unauthorized` on `/mcp` | The key in the URL or `Authorization` header doesn't match the workspace key |
| Claude Code doesn't list SignalDesk | Run `claude mcp list`. Add it with `--scope user` so it works in every folder, then start a new session |
| A quote shows **⚠ Not in source** | Ask Claude to fix it with the exact words; it calls `update_signal_quote` |
| Claude created a duplicate request | Open either request. **Possible duplicates** offers *Merge into this request* |
| A customer can't see a request | It must be switched **Visible in customer portal**, and one of its quotes must come from that customer's account |
| Emails show *logged*, not *sent* | Demo mode. Add the `SMTP_*` settings to send real email |

---

<div align="center">

Built with FastAPI, HTMX and the MCP Python SDK · **No AI inside**: your own Claude does the reading, SignalDesk keeps the receipts.

</div>
