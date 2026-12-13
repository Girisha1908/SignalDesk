# SignalDesk

SignalDesk keeps every customer request with the customer's own words and the revenue behind it.

Your team's Claude reads call notes, transcripts and emails, and logs each feature request, opportunity and risk into SignalDesk through MCP. Every quote is checked against its source. Requests from different customers are merged into one, ranked by the yearly revenue asking for them, and each customer sees the outcome in their own private portal.

SignalDesk has no AI inside. Claude runs in your own Claude account and reaches SignalDesk only through the MCP connector. Quote checking, duplicate detection, revenue ranking, emails and the weekly digest are plain Python, SQL and templates.

## Contents

1. [Links](#links)
2. [Demo logins](#demo-logins)
3. [Connect Claude](#connect-claude)
4. [Try it in five minutes](#try-it-in-five-minutes)
5. [Using your own transcripts](#using-your-own-transcripts)
6. [Prompts to try](#prompts-to-try)
7. [Features](#features)
8. [MCP tools](#mcp-tools)
9. [Privacy and permissions](#privacy-and-permissions)
10. [Architecture](#architecture)
11. [Run it locally](#run-it-locally)
12. [Tests](#tests)
13. [Pricing](#pricing)

## Links

| What | Link |
| --- | --- |
| Website | https://signaldesk-dam8.onrender.com |
| Team app | https://signaldesk-dam8.onrender.com/app/login |
| Customer portal | https://signaldesk-dam8.onrender.com/portal/login |
| MCP server (no sign-in) | `https://signaldesk-dam8.onrender.com/mcp/k/<workspace key>` |
| MCP server (API key) | `https://signaldesk-dam8.onrender.com/mcp` with the header `Authorization: Bearer <workspace key>` |
| Sample inputs | https://signaldesk-dam8.onrender.com/samples.zip |
| Health check | https://signaldesk-dam8.onrender.com/healthz |
| Product spec | [docs/SPEC.md](docs/SPEC.md) |

The workspace key and the demo passwords are in the submission, not in this public repository.

## Demo logins

The live app runs a made-up company, **Northwind Spend**, a spend-management platform (corporate cards, expense reports, vendor payments). **It starts empty, like a real workspace:** Claude creates each customer account, signal, request and contact from the calls, transcripts and emails you give it.

| Role | Log in at | Email | What they can do |
| --- | --- | --- | --- |
| Team admin | `/app/login` | `admin@northwind.demo` | Everything, including portal visibility, customer emails, customer logins and resetting the demo |
| Team member | `/app/login` | `liam@northwind.demo` | Edit signals, requests and tasks |
| Customer | `/portal/login` | added by the admin in **Settings > Customer logins** once Claude has created the account (e.g. `ops@zippyrides.demo` for Zippy Rides) | See their own account's visible requests only |

To start again from an empty workspace, log in as the admin and open **Settings > Demo data > Reset demo data**. Everyone is logged out and all customers, signals, requests and customer logins are removed.

## Connect Claude

### Claude on the web or the desktop app

1. Open **Settings > Connectors > Add custom connector**.
2. Name it **SignalDesk**, paste the no sign-in MCP link, choose **No sign-in**, and save. To keep the key out of the URL, paste `https://signaldesk-dam8.onrender.com/mcp` instead, choose **API key**, and paste the key.
3. Start a new chat, turn on SignalDesk in the tools menu under the message box, and ask: "What's in my SignalDesk workspace?"

On Claude Team and Enterprise plans, an organization owner may need to add the connector first.

### Claude Code

```bash
claude mcp add --scope user --transport http signaldesk https://signaldesk-dam8.onrender.com/mcp \
  --header "Authorization: Bearer <workspace key>"
claude mcp list
```

Start a new session and type `/mcp` to see the 18 SignalDesk tools.

## Try it in five minutes

The [samples](samples/) folder holds three conversations from three different customers. Each asks for the same report in different words. Admins can also download them from the Overview page.

1. **Log a call.** Paste [`samples/call_note.txt`](samples/call_note.txt) into Claude and say "Log the signals from this in SignalDesk." Claude creates the Zippy Rides account, saves the call note, logs each signal with the customer's exact words, and replies with links into the app.
2. **Check the evidence.** In the team app, open **Requests > Scheduled Excel export of expense reports**. The quote is marked *Quote verified*. Click **View source** to see it highlighted in the call note.
3. **Watch duplicates merge.** Paste [`samples/transcript.txt`](samples/transcript.txt) and [`samples/email.txt`](samples/email.txt) the same way. Claude creates Kestrel Health and Lumen Jewels, and their requests add evidence to the same one instead of creating new ones: 3 accounts and ₹51L of yearly revenue (the demo fills in each demo customer's revenue and tier when Claude creates it). Claude also saves Rohan Mehta, Dr. Anil Rao, Meera Iyer and Priya Nair as contacts from the email addresses in the samples.
4. **Process the inbox.** Say "Process my SignalDesk inbox." The queued Tunebox Audio call adds a fourth account (₹63L). You can queue your own calls and emails in **Inbox > Add to inbox** too.
5. **Email the customers.** On the request, set **Status** to *Planned* or *Shipped* and write a **Note for customers**. The **Email customers** box previews one email per contact at every account that asked. Contacts come from Claude (an email's sender) or from the **Contacts** card on the Account page. To make the emails personal, click **Draft emails with Claude**, copy the prompt ("Draft the 'shipped' emails for request #12 in SignalDesk.") and paste it into Claude. Claude writes one short email per contact from their own words and saves it as a draft; the preview marks it "Drafted by Claude", anyone can edit it, and anyone without a draft gets the plain template. A person the transcript named without an email shows as "Ravi (Acme Corp): no email, add one" with a field to add it; Claude never guesses an address. Nothing is sent until an admin clicks **Confirm and send**; Claude cannot send email.

**Your own transcripts.** Paste any call transcript into Claude and say "Log the signals from this in SignalDesk." Companies outside the demo get no revenue: they show **Not set** (never ₹0) with an **Add ARR** link, a request shows "₹18L + 2 accounts not set", and the Requests list ranks by known revenue, then by number of accounts. Claude sets revenue only when the source states an amount.
6. **Check the Outbox.** Every email is listed with its status. On the demo they are logged instead of delivered; add SMTP settings to send them for real. Nobody gets the same email twice.

## Using your own transcripts

Any meeting transcript, call note or email works, not just the samples.

- **In Claude:** paste the text or attach the file and say "Log the signals from this in SignalDesk."
- **Through the Inbox:** in the team app, open **Inbox > Add to inbox**, paste the text or upload a `.txt`, `.vtt` or `.md` file, and later ask Claude to "Process my SignalDesk inbox."
- **By email:** a mail forwarder can post to `/inbound/<inbound token>` (see [docs/SPEC.md](docs/SPEC.md)). The sender's domain is matched to an account.

If the customer isn't one of the existing accounts, Claude creates it. A single text can be up to 200 KB (several hours of talk); split anything longer. Audio and video need to be exported as a transcript first; `.vtt` caption files from Zoom, Meet or Teams work.

## Prompts to try

**Log**

- "Log the signals from this call in SignalDesk." (paste a call note, transcript or email first). Then open **Requests**: the request has the customer's exact quote, the account and its revenue.
- "Process my SignalDesk inbox." Then open **Inbox**: both queued items are processed, and **Requests** has a 4th account on the Excel request.

**Decide**

- "What should we build next?" Claude ranks open requests by known revenue, then by number of accounts. **Requests** shows the same order.
- "Which enterprise accounts mentioned API latency or stalled onboarding in the last 30 days? Show the quotes." Claude answers with each account's exact quotes, the date and the time in the call. Its links open the source with the quote highlighted.

**Follow up**

- "Which customers are waiting on us for an update?" Then open **Requests → Waiting on us**: the same customers, with a **Send update** button. It stays empty until a planned request has gone 30 days without an update.
- "Create a task to follow up with Zippy Rides." Then open **Action Centre**: the task is there, marked "Created by Claude", owned by the admin and due in 3 days.
- "Draft the shipped emails for the Excel export request." Set the request to *Shipped* first. Then open the request: each contact has a personal email marked "Drafted by Claude". Edit any of them, click **Confirm and send**, and check the **Outbox**.

**Review**

- "What happened this week?" Then open **Monday digest**: the same numbers, with the top requests drawn as revenue bars.

More prompts:

| Prompt | What Claude does |
| --- | --- |
| "How many accounts want Excel exports, and how much revenue is behind it?" | Finds the request and reports its accounts and revenue |
| "Kestrel Health's contract is ₹24 lakh a year." | Records the account's yearly revenue (Claude never estimates it) |
| "That quote isn't exact. Fix it with the words from the email." | Replaces the quote and checks it against the source again |

## Features

### Team app (`/app`)

| Screen | What it shows |
| --- | --- |
| Overview | Open requests, revenue behind them, opportunities, risks, verified-quote share, customers waiting, revenue at risk, top requests and recent Claude activity. Admins also see a "Try it in Claude" panel with the test prompts |
| Inbox | Conversations queued for Claude, with an upload form |
| Requests | All requests with revenue, accounts, mentions, status and a portal switch; tabs by status, including *Waiting on us* |
| Request detail | Description and impact, every quote with its source, the Claude summary, possible duplicates with a merge button, and the customer email preview |
| Signals | Opportunities and risks with their category, quote check and a one-click task |
| Accounts | Each customer with its revenue, people, contacts, signals, requests and sources |
| Action Centre | Tasks with owner and due date |
| Monday digest | The weekly summary, sent to the team every Monday at 9:00 IST |
| Outbox | Every customer and digest email with its status |
| Activity | One line for every change, by Claude or by a person |
| Settings | Connector status, inbound email, signal categories, customer logins, team and demo reset |

### Quote checks

Every quote is compared with the full text of its source.

| Result | Meaning |
| --- | --- |
| Quote verified | The words appear in the source exactly (ignoring case, spacing and quote marks) |
| Close match | At least 90% similar to a passage in the source |
| Not in source | Not found; Claude is asked to correct it |

### Duplicate detection

Before Claude creates a request, SignalDesk compares its title with every open request using Postgres trigram similarity. At 45% or more it creates nothing and returns the likely matches, so Claude adds the evidence to the existing request instead.

### Revenue ranking

Each request's revenue is the sum of the yearly contract values of the distinct accounts asking for it. It is computed on the fly and shown in Indian format (₹42L, ₹1.2Cr).

### Closing the loop

When a request is planned or shipped, an admin previews the email to every contact on the accounts that asked and confirms before anything is sent. With SMTP settings, emails go out; without them they are logged in the Outbox. Customers see the status in their portal.

### Waiting on us and the Monday digest

SignalDesk tracks how long each customer on a planned or building request has gone without an update (30 days by default, set with `STALE_AFTER_DAYS`), and offers a one-click update email. The Monday digest summarises the last seven days for the team; a GitHub Actions workflow sends it every Monday.

## MCP tools

| Tool | Purpose |
| --- | --- |
| `whoami` | Workspace, currency, counts, active categories and the logging rules |
| `list_accounts` | Find an account before creating one |
| `upsert_account` | Create an account, or return the existing one if the name or domain matches |
| `set_account_arr` | Record an account's yearly contract value |
| `log_source` | Save a call note, transcript, email or inbox item with its full text |
| `log_signal` | Log a request, opportunity or risk with the customer's exact quote |
| `update_signal_quote` | Correct a quote and check it again |
| `find_requests` | Search existing requests by similarity |
| `upsert_feature_request` | Create a request or add evidence to one; returns possible duplicates |
| `add_person_fact` | Record a fact about a stakeholder |
| `create_task` | Add a follow-up to the Action Centre |
| `get_board` | Top requests, opportunities, risks and tasks, for the workspace or one account |
| `get_inbox` | List unprocessed inbox items with their text |
| `ignore_inbox_item` | Mark an inbox item as having no customer signal |
| `list_waiting` | Customers waiting on planned or building requests |
| `get_digest` | This week's digest |
| `search_signals` | Search signals across accounts by words, segment, type, category and date, with exact quotes and in-call timestamps |
| `add_contact` | Save a customer contact named in a source, with an email only when the source shows it, for planned / shipped emails |
| `get_request_contacts` | Read a request's contacts with the exact words their account used (read-only) |
| `save_email_drafts` | Save personal planned / shipped email drafts; a person reviews, edits and sends them in the app |

Every tool returns compact JSON with an `app_url` so Claude can link straight into the app, and every write appears in Activity.

## Privacy and permissions

**People only.** No MCP tool can change a request's status, show a request to customers, send email, approve or rename signal categories, create logins or read keys. No tool accepts a status or portal-visibility argument.

**Customer portal.** A customer sees a request only when it is switched visible and at least one of its quotes came from their own account. They see the title, status, the team's note and the date they first raised it. They never see quotes, summaries, revenue, other customers, people or tasks, and every `/app` page returns 403 for them.

**Workspaces.** Every query is filtered by workspace. A key, token or login reaches only its own workspace.

**Secrets.** Only SHA-256 hashes of the workspace key and inbound token are stored. Passwords are hashed with bcrypt.

## Architecture

One Python service, one Postgres database, one deploy.

```
Claude (MCP, streamable HTTP)  ->  /mcp               \
Team (browser)                 ->  /app                |->  app/services/  ->  Postgres (Neon)
Customers (browser)            ->  /portal             |    (every write adds an activity row)
Mail forwarder (JSON)          ->  /inbound/<token>   /
```

| Layer | Choice |
| --- | --- |
| Web | FastAPI, Jinja2, HTMX, Tailwind (the built CSS is committed, so the deploy needs no Node) |
| MCP | Official MCP Python SDK v2 (`MCPServer`), streamable HTTP, stateless, JSON responses |
| Data | SQLAlchemy 2 and Alembic on Postgres, with `pg_trgm` for duplicate detection |
| Auth | MCP: bearer key or secret-path key. Web: signed session cookie, bcrypt, roles admin, member and customer |
| Email | `smtplib` in a background task, or logged only in demo mode |

MCP tools and web routes both call `app/services/`, so Claude and people go through the same checks and the same activity log.

```
app/
  main.py          entry point: /mcp dispatch, routers, sessions
  mcp_server.py    the 20 MCP tools and Claude's instructions
  services/        signals, requests, accounts, tasks, activity, categories, users,
                   workspace, quotes, outbox, inbox, waiting, digest
  routes/          site, team, htmx, portal, inbound, cron
  templates/       site, team, portal, components
migrations/        Alembic 0001 to 0005
scripts/seed.py    the Northwind Spend demo
samples/           the three demo conversations
tests/             162 tests
docs/SPEC.md       the full product spec
```

## Run it locally

Requirements: Python 3.12 and a Postgres database (the project uses [Neon](https://neon.tech)).

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
```

Fill in `.env`:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Postgres connection string |
| `TEST_DATABASE_URL` | A separate database for tests (they drop every table) |
| `SECRET_KEY` | 32 or more random characters, for session cookies |
| `BASE_URL` | Where the app runs, for example `http://127.0.0.1:8010` |
| `DEMO_WORKSPACE_KEY`, `DEMO_INBOUND_TOKEN` | The MCP key and inbound token (only their hashes are stored) |
| `DEMO_ADMIN_PASSWORD` | Team login password (admin and member) |
| `STALE_AFTER_DAYS` | Optional. Days before a customer counts as waiting (default 30) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional. Without them emails are logged only |

Any unset `DEMO_*` value is generated by the seed and printed once. Then:

```bash
alembic upgrade head
python -m scripts.seed
uvicorn app.main:app --host 127.0.0.1 --port 8010 --proxy-headers
```

Open http://127.0.0.1:8010. Claude Code can connect to `http://127.0.0.1:8010/mcp` directly; Claude on the web needs HTTPS, so use a tunnel such as `ngrok http 8010`.

After changing templates, rebuild the CSS with `npm install` (once) and `npm run build:css`.

## Tests

```bash
pytest
```

162 tests. They need `TEST_DATABASE_URL` and refuse to run against `DATABASE_URL`. They cover both MCP sign-in methods and every tool, quote checks, duplicate detection, revenue ranking, customer emails (with a fake SMTP server), the inbox and inbound endpoint, Waiting on us, the digest, the website (including a check that no key or password appears on it), every team-app role, every portal privacy rule, and an end-to-end run of the demo.

## Pricing

The same two options as the landing page:

- **Software: free and open source.** Claude does the thinking, so running SignalDesk costs less than a dollar per customer a month. The **Team** plan is $10 per team member a month and adds renewal reports, CRM integration, issue tracker integration and a branded customer portal. The core is free forever, and your customers' logins are always free.
- **Setup and services: $150 to $200, one time.** We set up SignalDesk and connect Claude, migrate and de-duplicate your past call notes and transcripts, and build Claude workflows for your CS playbooks and templates. The landing page's "Talk to us" button mails `SUPPORT_EMAIL` (hidden when it isn't set).
