# Shramii · Voice AI Agent

An Agentic AI confirming next-day appliance repairs. The simulator uses fictional customers only. It must never place real calls.

## Run the call queue

Use Python 3.10 or 3.11 and Node.js 22.12 or later in the 22.x series. For a fresh Windows checkout, run these commands in PowerShell from the repository root.

```powershell
python -m venv .venv
$env:PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:PYTHON -m pip install -r backend/requirements-dev.txt
& $env:PYTHON -m pytest -q backend/tests
cd web
npm.cmd ci
npm.cmd test
npm.cmd run test:integration
npm.cmd run build
npm.cmd run dev
```

On later runs set `PYTHON` to the virtual environment interpreter again or activate the environment, then run `npm run dev` from `web`. On Linux or macOS, activate the virtual environment and use `python3` and `npm`.

The development command starts FastAPI on 127.0.0.1:8000 when available. If another process owns port 8000, FastAPI reserves a free local port and Vite forwards HTTP and WebSocket traffic to it automatically. Use the **API docs** and **Local** URLs printed by this run. An older tab may be connected to a different session.

Open the local URL printed by Vite, normally [localhost:5173](http://localhost:5173). Search by name, appliance, booking ID or area, select a visit and click **Simulate call**. This is a rule-based text simulation. Database storage is optional. There is no telephony or language model.

To run separately, start `python -m uvicorn backend.main:app --reload` from the repository root and `npm run dev:web` from `web` in a second terminal. Set `SHRAMII_API_TARGET` in that terminal if the API is on a different port. Optional backend settings are in `backend/.env.example`. Copy it to `backend/.env` to customize the browser origin allowlist or log level. No keys are required.

## Phase 3 database mode

Start Docker Desktop with Linux containers. After installing the dependencies above, run `npm run dev:db` from `web`. This starts PostgreSQL and MongoDB, waits for both health checks, then starts FastAPI and Vite. Check `/api/health` on the Vite URL for `"storage":"database"`. Ctrl+C stops the app. Run `docker compose stop` at the repository root to stop the databases. Named volumes preserve the data. The default `npm run dev` still uses memory unless SHRAMII_STORAGE is set to database.

Use only fictional data on a trusted local machine. The Compose services bind to localhost, PostgreSQL uses demo credentials and MongoDB has no authentication. Use dedicated empty databases for custom connection URLs in `backend/.env`. Migrations and demo seeding run automatically on first use.

### Where the data goes

- **PostgreSQL** keeps customers, explicit language preferences, opt-outs, visits, responses, escalations, the waiting list and schedule in related tables. Transactions protect call versions and the unique technician/date/hour constraint rejects double bookings. The [schema](backend/migrations/001_visits.sql) permits disjoint two-hour slots starting at 09, 11, 14 and 16.
- **MongoDB** stores a versioned document per call update. Turns, extracted fields and decisions can vary by conversation. PostgreSQL saves the live snapshot and pending document together. The app retries delivery every five seconds and on startup. Stable document IDs make retries safe. Both databases must be reachable at startup.

The first migration seeds ten visits for the next Bengaluru calendar day, three technicians and four additional waiting customers. These dates stay fixed on restart. The reservations are provisional. Cancelling releases a slot. Restarting the conversation preserves history and does not undo cancellation or opt-out. Automatic reassignment and finalization belong to the scheduling phase.

To inspect [tomorrow's schedule by technician](backend/queries/tomorrow.sql) from PowerShell at the repository root, run the following command. It returns no rows once the original service day is no longer tomorrow.

```powershell
Get-Content backend/queries/tomorrow.sql | docker compose exec -T postgres psql -U shramii -d shramii
```

On a fresh database, start SR-1001 and enter `Hindi mein baat kijiye`, `1`, `Motor noise`, then `human`. The last message creates a human review case. The separate command `do not call me again` records an opt-out and blocks future calls. These are explicit simulator commands. To inspect the full document and find all handoff events, open `docker compose exec mongo mongosh shramii` and run the queries below after the next delivery cycle.

```js
db.call_events.findOne({ _id: "SR-1001:5" })
db.call_events.find({ human_handoff: true }, { visit_id: 1, decision: 1, extracted: 1 })
```

The saved document includes these fields, alongside the complete transcript.

```json
{
  "_id": "SR-1001:5",
  "visit_id": "SR-1001",
  "version": 5,
  "extracted": { "choice": "confirm", "problem": "Motor noise" },
  "human_handoff": true,
  "decision": "Human requested"
}
```

## Try a bilingual conversation

1. Select **Aditi Rao** or **Meera Joshi**. Their bookings have no saved language, so the greeting asks in both languages. Arjun Sharma starts in Hindi and Divya Nair starts in English.
2. Type `Hindi mein baat kijiye` or choose **हिंदी**. Once the menu appears, use 1 to confirm, 2 to cancel or 3 to reschedule. The digits are reserved for booking decisions.
3. After confirming, type `My washing machine is leaking`. The agent asks for a landmark in English.
4. Choose **हिंदी** or type `हिंदी में बात कीजिए`. The agent repeats the landmark question in Hindi and keeps the existing problem and confirmation.
5. Reply `मेट्रो स्टेशन के पास`, then `After 3 PM`. The simulation finishes in English.

The detector uses Devanagari and common English and Romanized Hindi words. Short names, digits and mixed replies may be ambiguous. When uncertain, the simulator keeps the current language or repeats the bilingual greeting. The language buttons allow an explicit switch at any active step.

Each visit has one active transcript. Open the same visit in a second tab to see live updates. Refreshing the page preserves saved turns while the backend runs. **Restart** clears one visit for all viewers. Restarting Python clears sessions only in memory mode. Use a single worker and only fictional data on localhost. This demo has no authentication or real booking writes.

## API walkthrough

Use [Swagger UI](http://127.0.0.1:8000/docs) to send requests or inspect [OpenAPI](http://127.0.0.1:8000/openapi.json). React sends writes over HTTP and subscribes to read-only WebSocket snapshots of the selected visit. Vite forwards both through `/api`.

| Method | Route | Result |
| --- | --- | --- |
| GET | `/api/health` | Service health and storage mode |
| GET | `/api/customers` | Mock customers and saved preferences, including four extra customers in database mode |
| GET | `/api/visits` | Tomorrow’s ten visits in time order |
| GET | `/api/technicians` | Three mock technicians |
| GET | `/api/calls/{visit_id}` | Current call or a version-zero preview |
| POST | `/api/calls/start` | Start or resume a call, or restart with `restart_version` |
| POST | `/api/calls/respond` | Validate a reply and return the updated conversation |
| WebSocket | `/api/ws/calls/{visit_id}` | Initial snapshot followed by updates for this visit |
| GET | `/api/schedule`, `/api/escalations` | Reservations and review cases in database mode |
| GET | `/api/waitlist` | Waiting customers in priority order in database mode |

For example, send `{"visit_id":"SR-1001"}` to the start endpoint. On a fresh server the version is 1. Send `{"visit_id":"SR-1001","version":1,"text":"Hindi"}` to the respond endpoint. Use the returned version for each subsequent reply. Sending `{"visit_id":"SR-1001","restart_version":2}` to start resets that call if version 2 is still current.

An unknown visit returns 404. Blank replies, inputs longer than 500 characters and malformed requests return 422. A stale version or a reply to an inactive call returns 409. Reload the current state and review the question before retrying. Never automatically replay a customer response. Logs record visit ID, step and version without logging the reply.

## Continuous integration and delivery

GitHub Actions checks the Python API, queue filters, TypeScript build and the client connection through the Vite proxy. A separate persistence job uses disposable Compose volumes to verify recovery across restarts, handoffs, opt-outs, cancellation, double-booking protection and the database launcher. Only enable SHRAMII_TEST_COMPOSE=1 against fresh disposable Compose databases. The browser check uses Chrome and Playwright on the CI runner. A successful frontend build on main produces a downloadable web artifact retained for 14 days. Serving it requires a running API and a reverse proxy for HTTP and WebSockets. There is no automatic public deployment.

## Delivery plan

Each change should be independently reviewable. Run the checks for the affected component before committing. Preserve commits when merging a milestone.

1. React, Vite, Tailwind CSS and shadcn/ui call queue.
2. FastAPI, REST, WebSocket updates and client integration.
3. PostgreSQL and MongoDB storage, waitlist data and double-booking protection.
4. Later phases add LangGraph, LangChain, FAQ retrieval, scheduling, human review and LangSmith tracing.
5. The final evaluation covers the eight assignment cases, ten JSONL examples, diagrams and demo.
