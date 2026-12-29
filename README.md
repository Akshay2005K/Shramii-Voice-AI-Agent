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

Open the local URL printed by Vite, normally [localhost:5173](http://localhost:5173). Search by name, appliance, booking ID or area, select a visit and click **Simulate call**. This is a rule-based text simulation. It has no telephony, model or database connection.

To run separately, start `python -m uvicorn backend.main:app --reload` from the repository root and `npm run dev:web` from `web` in a second terminal. Set `SHRAMII_API_TARGET` in that terminal if the API is on a different port. Optional backend settings are in `backend/.env.example`. Copy it to `backend/.env` to customize the browser origin allowlist or log level. No keys are required.

## Try a bilingual conversation

1. Select **Aditi Rao** or **Meera Joshi**. Their bookings have no saved language, so the greeting asks in both languages. Arjun Sharma starts in Hindi and Divya Nair starts in English.
2. Type `Hindi mein baat kijiye` or choose **हिंदी**. Once the menu appears, use 1 to confirm, 2 to cancel or 3 to reschedule. The digits are reserved for booking decisions.
3. After confirming, type `My washing machine is leaking`. The agent asks for a landmark in English.
4. Choose **हिंदी** or type `हिंदी में बात कीजिए`. The agent repeats the landmark question in Hindi and keeps the existing problem and confirmation.
5. Reply `मेट्रो स्टेशन के पास`, then `After 3 PM`. The simulation finishes in English.

The detector uses Devanagari and common English and Romanized Hindi words. Short names, digits and mixed replies may be ambiguous. When uncertain, the simulator keeps the current language or repeats the bilingual greeting. The language buttons allow an explicit switch at any active step.

Each visit has one transcript in FastAPI memory. Open the same visit in a second tab to see live updates. Refreshing the page preserves saved turns while the backend runs. **Restart** clears one visit for all viewers. Restarting the Python process clears every session. Use a single worker and only fictional data on localhost. This demo has no authentication or real booking writes.

## API walkthrough

Use [Swagger UI](http://127.0.0.1:8000/docs) to send requests or inspect [OpenAPI](http://127.0.0.1:8000/openapi.json). React sends writes over HTTP and subscribes to read-only WebSocket snapshots of the selected visit. Vite forwards both through `/api`.

| Method | Route | Result |
| --- | --- | --- |
| GET | `/api/health` | Service health and storage mode |
| GET | `/api/customers` | Ten mock customers and saved language preferences |
| GET | `/api/visits` | Tomorrow’s ten visits in time order |
| GET | `/api/technicians` | Three mock technicians |
| GET | `/api/calls/{visit_id}` | Current call or a version-zero preview |
| POST | `/api/calls/start` | Start or resume a call, or restart with `restart_version` |
| POST | `/api/calls/respond` | Validate a reply and return the updated conversation |
| WebSocket | `/api/ws/calls/{visit_id}` | Initial snapshot followed by updates for this visit |
| GET | `/api/schedule`, `/api/escalations` | Empty lists until scheduling and human review are implemented |

For example, send `{"visit_id":"SR-1001"}` to the start endpoint. On a fresh server the version is 1. Send `{"visit_id":"SR-1001","version":1,"text":"Hindi"}` to the respond endpoint. Use the returned version for each subsequent reply. Sending `{"visit_id":"SR-1001","restart_version":2}` to start resets that call if version 2 is still current.

An unknown visit returns 404. Blank replies, inputs longer than 500 characters and malformed requests return 422. A stale version or a reply to an inactive call returns 409. Reload the current state and review the question before retrying. Never automatically replay a customer response. Logs record visit ID, step and version without logging the reply.

## Continuous integration and delivery

GitHub Actions checks the Python API, queue filters, TypeScript build and the client connection through the Vite proxy. The integration test uses isolated ports 18007 and 15173. The browser check uses Chrome and Playwright on the CI runner. A successful frontend build on main produces a downloadable web artifact retained for 14 days. Serving it requires a running API and a reverse proxy for HTTP and WebSockets. There is no automatic public deployment.

## Delivery plan

Each change should be independently reviewable. Run the checks for the affected component before committing. Preserve commits when merging a milestone.

1. React, Vite, Tailwind CSS and shadcn/ui call queue.
2. FastAPI, REST, WebSocket updates and client integration.
3. Next up is PostgreSQL and MongoDB storage, waitlist data and double-booking protection.
4. Later phases add LangGraph, LangChain, FAQ retrieval, scheduling, human review and LangSmith tracing.
5. The final evaluation covers the eight assignment cases, ten JSONL examples, diagrams and demo.
