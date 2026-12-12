# SignalDesk: submission

> The workspace key and the demo passwords are shared privately with the submission, not in this public repository.

## 1. Live application link

- Website: **https://signaldesk-dam8.onrender.com**
- Team app: **https://signaldesk-dam8.onrender.com/app/login**
- Customer portal: **https://signaldesk-dam8.onrender.com/portal/login**

## 2. Test login credentials

Demo accounts only, in the made-up Northwind Spend workspace.

| Role | Where | Email | Password |
| --- | --- | --- | --- |
| Team admin | https://signaldesk-dam8.onrender.com/app/login | `admin@northwind.demo` | shared privately |
| Customer (Zippy Rides) | https://signaldesk-dam8.onrender.com/portal/login | `ops@zippyrides.demo` | shared privately |

To start from a clean demo at any time, open **Settings → Reset demo data** as the admin.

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
   Claude calls `whoami`, `log_source`, `log_signal`, `find_requests` and `upsert_feature_request`, and replies with links into the app.
5. See the result in the app (log in as the team admin):
   - **Requests:** the new "Scheduled Excel export…" request with its account, mentions and ARR.
   - **The request itself:** open it to see the quote with **✓ Quote verified**, and click *View source* to see the quote highlighted in the call note.
   - **Signals:** the new opportunity (two new city teams).
   - **Activity:** one line per tool Claude called.
6. Optional, to see the other features:
   - Paste `samples/transcript.txt` and `samples/email.txt` the same way. They add evidence to the same request instead of creating duplicates (3 accounts, ₹51L ARR).
   - Say **"Process my SignalDesk inbox"**. The seeded Tunebox call adds a 4th account.
7. Tell the customers by email:
   - On the request page, set **Status** to *Planned* or *Shipped* and write a **Note for customers** (it goes into the email).
   - The **Email customers** box previews one email for each contact at every account that asked (here Zippy Rides, Kestrel Health and Lumen Jewels), with the subject and body. Nothing is sent until an admin clicks **Confirm and send**. Claude cannot send emails.
   - Open the **Outbox** to see each email and its status. On the demo, emails are logged there instead of being delivered; with SMTP settings they are sent for real. Nobody gets the same email twice.
8. Check **Waiting on us** (best right after **Reset demo data**):
   - Ask Claude **"Which customers are waiting on us for an update?"** It calls `list_waiting` and lists Zippy Rides and Deskhive Coworking, 34 days without an update on "Auto-map GL codes on card spends" (planned).
   - In the app, the Overview card **Customers waiting** shows 2 and the ARR involved (₹33L). Open **Requests → Waiting on us**, click **Send update**, check the preview and click **Confirm and send**. The pairs leave the list, and the emails show in the Outbox.
   - The customer portal shows nothing about days waiting.
9. Check the **Monday digest**:
   - Ask Claude **"What happened this week?"** It calls `get_digest`: new requests, new risks, ARR at risk, top 3 requests by ARR and who is waiting.
   - In the app, open **Monday digest**, click **Send now**, then open the **Outbox**: one digest each for the admin and the member. Clicking again the same week sends nothing new. A GitHub Actions workflow sends it every Monday at 9:00 IST.

## 5. No AI inside

SignalDesk contains no AI model keys, SDKs or model calls. Claude runs in the evaluator's own Claude account and reaches SignalDesk only through the MCP connector. The "Claude summary" on a request is plain text Claude sends in through a tool. Quote checking, duplicate detection, ARR, emails, the inbox, Waiting on us and the Monday digest are plain Python, SQL (`pg_trgm`) and templates.
