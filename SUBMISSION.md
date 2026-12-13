# SignalDesk: submission

> The workspace key and the demo passwords are shared privately with the submission, not in this public repository.

## 1. Live application link

- Website: **https://signaldesk-dam8.onrender.com**
- Team app: **https://signaldesk-dam8.onrender.com/app/login**
- Customer portal: **https://signaldesk-dam8.onrender.com/portal/login**

## 2. Test login credentials

Demo accounts only, in the made-up Northwind Spend workspace. **The workspace starts empty, like a real customer's:** there are no pre-filled customers. Claude creates every account, signal, request and contact from the conversations you give it.

| Role | Where | Email | Password |
| --- | --- | --- | --- |
| Team admin | https://signaldesk-dam8.onrender.com/app/login | `admin@northwind.demo` | shared privately |
| Customer | https://signaldesk-dam8.onrender.com/portal/login | you create it in **Settings → Customer logins** after Claude has created the account (step 8) | you choose it |

To start from an empty workspace at any time, open **Settings → Reset demo data** as the admin.

## 3. MCP server link

| Sign-in option in Claude | Connector URL |
| --- | --- |
| **No sign-in** (easiest) | `https://signaldesk-dam8.onrender.com/mcp/k/<workspace key>` |
| **API key** | `https://signaldesk-dam8.onrender.com/mcp`, with API key `<workspace key>` |

Both URLs reach the same demo workspace. An unknown key gets HTTP 401.

## 4. MCP setup instructions

1. In Claude, open **Settings → Connectors → Add custom connector**.
2. Name it **SignalDesk**. Paste the **No sign-in** URL from section 3 and choose **No sign-in**. Or paste `https://signaldesk-dam8.onrender.com/mcp`, choose **API key**, and paste the key. Save.
3. In a new chat, turn the SignalDesk connector on (the tools menu under the message box).
4. Log in to the team app as the admin. The **Try it in Claude** panel on Overview has the four test prompts with copy buttons and a **Download sample files** link. Paste the contents of [`samples/call_note.txt`](samples/call_note.txt) into Claude and say:
   **"Log the signals from this in SignalDesk"**.
   Claude creates the Zippy Rides account (`upsert_account`), then calls `log_source`, `log_signal`, `find_requests` and `upsert_feature_request`, and replies with links into the app.
5. See the result in the app (log in as the team admin):
   - **Requests:** the new "Scheduled Excel export…" request with its account, mentions and ARR.
   - **The request itself:** open it to see the quote with **✓ Quote verified**, and click *View source* to see the quote highlighted in the call note.
   - **Signals:** the new opportunity (two new city teams).
   - **Activity:** one line per tool Claude called.
6. Optional, to see the other features:
   - Paste `samples/transcript.txt` and `samples/email.txt` the same way. Claude creates Kestrel Health and Lumen Jewels, and their asks add evidence to the same request instead of creating duplicates: 3 accounts, ₹51L ARR. (In the demo, each demo customer's ARR and tier fill in when Claude creates it.) Claude also saves Rohan Mehta, Dr. Anil Rao, Meera Iyer and Priya Nair as contacts (`add_contact`) from the email addresses in the samples.
   - Say **"Process my SignalDesk inbox"**. The queued Tunebox call adds a 4th account (₹63L); the Deskhive email becomes a card-adoption risk.
   - Ask **"Which enterprise accounts mentioned stalled onboarding in the last 30 days? Show the quotes."** Claude calls `search_signals` and answers with exact quotes, dates and call timestamps.
7. Tell the customers by email:
   - On the request page, set **Status** to *Planned* or *Shipped* and write a **Note for customers** (it goes into the email).
   - The **Email customers** box previews one email for each contact at every account that asked (Rohan Mehta, Dr. Anil Rao, Meera Iyer and Priya Nair), with the subject and body. Contacts come from Claude or the **Contacts** card on each Account page, where an admin can add one or switch their emails off. Nothing is sent until an admin clicks **Confirm and send**. Claude cannot send emails.
   - Open the **Outbox** to see each email and its status. On the demo, emails are logged there instead of being delivered; with SMTP settings they are sent for real. Nobody gets the same email twice.
8. Check the **customer portal**:
   - In **Settings → Customer logins**, create a login for Zippy Rides (e.g. `ops@zippyrides.demo`, a password of your choice).
   - On the Excel request, switch **Visible in portal** on. In an incognito window, log in at the portal: Zippy Rides sees the request title, status and note, with no ARR, no quotes and nothing about other accounts.
   - **Waiting on us** lists customers on planned or building requests with no update for 30 days, so it stays empty on a fresh workspace. Ask Claude **"Which customers are waiting on us for an update?"** to see `list_waiting` answer.
9. Check the **Monday digest**:
   - Ask Claude **"What happened this week?"** It calls `get_digest`: new requests, new risks, ARR at risk, top 3 requests by ARR and who is waiting.
   - In the app, open **Monday digest**, click **Send now**, then open the **Outbox**: one digest each for the admin and the member. Clicking again the same week sends nothing new. A GitHub Actions workflow sends it every Monday at 9:00 IST.

### Prompts to try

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

### Try your own data

Paste any call transcript into Claude and say "Log the signals from this in SignalDesk." Then open Accounts and add each new customer's yearly revenue, so requests rank by money. Customers' emails come from the transcript; add any that are missing on the account page.

## 5. No AI inside

SignalDesk contains no AI model keys, SDKs or model calls. Claude runs in the evaluator's own Claude account and reaches SignalDesk only through the MCP connector. The "Claude summary" on a request is plain text Claude sends in through a tool. Quote checking, duplicate detection, ARR, emails, the inbox, Waiting on us and the Monday digest are plain Python, SQL (`pg_trgm`) and templates.
