# Shramii · Voice AI Agent

Shramii helps dispatch staff confirm next-day appliance repairs, allocate technician slots and handle exceptions. The local simulator uses fictional customers. Neither mode places phone calls.

Open **Reviews** to claim an urgent case, inspect the transcript and record a resolution. A resolution closes the task while preserving the customer's booking and opt-out. Each visit has a review history.

For the separate, single-organisation operator pilot, see [Operations and staging](docs/operations.md). Keep the default demo on localhost and use fictional data until staging checks are complete.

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

Open the local URL printed by Vite, normally [localhost:5173](http://localhost:5173). Search by name, appliance, booking ID or area, select a visit and click **Simulate call**. The simulator supports typing and optional Groq transcription and browser playback with LangGraph, model interpretation and database storage. It makes no phone calls.

To run separately, start `python -m uvicorn backend.main:app --reload` from the repository root and `npm run dev:web` from `web` in a second terminal. Set `SHRAMII_API_TARGET` in that terminal if the API is on a different port. Optional backend settings are in `backend/.env.example`. Copy it to `backend/.env` to customize the browser origin allowlist or log level. No keys are required.

## Phase 3 database mode

Start Docker Desktop with Linux containers. After installing the dependencies above, run `npm run dev:db` from `web`. This starts PostgreSQL and MongoDB, waits for both health checks, then starts FastAPI and Vite. Check `/api/health` on the Vite URL for `"storage":"database"`. Ctrl+C stops the app. Run `docker compose stop` at the repository root to stop the databases. Named volumes preserve the data. The default `npm run dev` still uses memory unless SHRAMII_STORAGE is set to database.

Use only fictional data on a trusted local machine. The Compose services bind to localhost, PostgreSQL uses demo credentials and MongoDB has no authentication. Use dedicated empty databases for custom connection URLs in `backend/.env`. Migrations and demo seeding run automatically on first use.

### Where the data goes

- **PostgreSQL** keeps customers, explicit language preferences, opt-outs, visits, responses, escalations, the waiting list and schedule in related tables. Transactions protect call versions and the unique technician/date/hour constraint rejects double bookings. The [schema](backend/migrations/001_visits.sql) permits disjoint two-hour slots starting at 09, 11, 14 and 16.
- **MongoDB** stores a versioned document per call update. Turns, extracted fields and decisions can vary by conversation. PostgreSQL saves the live snapshot and pending document together. The app retries delivery every five seconds and on startup. Stable document IDs make retries safe. Both databases must be reachable at startup.

The first migration seeds ten visits for the next Bengaluru calendar day, three technicians and four additional waiting customers. On startup, `npm run dev:db` advances a stale single-day mock schedule to tomorrow in Bengaluru. It keeps IDs, times, cancellations, opt-outs and conversation history. The migration cascades date changes to reservations. Mixed-day or unknown visit sets are left alone. To preserve fixed dates set `$env:SHRAMII_ROLL_DEMO_DATE='0'` in PowerShell before launch. The reservations are provisional. Cancelling releases a slot. Restarting the conversation preserves history and does not undo cancellation or opt-out. The scheduling policy below applies to new replies.

To inspect [tomorrow's schedule by technician](backend/queries/tomorrow.sql) from PowerShell at the repository root, run the following command. Restart the demo launcher after midnight to advance the service day before running the query.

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

## Phase 4 conversation agent

After upgrading from Phase 3, install the updated Python dependencies once using the interpreter that runs FastAPI. From the project root with the virtual environment active, run `python -m pip install -r backend/requirements-dev.txt`. Start the full stack with `npm.cmd --prefix web run dev:db` or use `npm.cmd --prefix web run dev` for memory mode.

Each reply runs through [the graph](backend/agent.py). The calling node handles booking decisions. The detail node collects missing fields. The decision node routes unclear replies to clarification or review. Urgent issues and opt-outs go directly to handoff. Each accepted reply creates one versioned snapshot. Review cases appear at `/api/escalations`. Memory mode loses cases and opt-outs on backend restart. No external reviewer is contacted.

Set `GROQ_API_KEY` in the ignored `backend/.env` and restart the server. A local key overrides a machine key. An explicitly empty process variable disables Groq for offline tests. Run `python -m backend.check_providers` from the root to check Groq and simulate its cooldown.

Menu digits, language switches and explicit safety commands use local rules. For other replies Groq (`openai/gpt-oss-20b`) gets one attempt of up to 7 seconds. If it fails or is unavailable, local rules handle the same reply. HTTP 429 pauses Groq for Retry-After or 60 seconds by default. Network and server errors pause it for at least 15 seconds. The next eligible reply after cooldown automatically uses Groq again.

Use fictional data only. Groq may receive the current reply, the last five conversation turns, language, step, choice and collected details. It can generate a short acknowledgement in the same structured extraction request. The server validates the wording and substitutes verified fields. It controls the next question and all booking decisions. Keep keys out of Git.

Try these scenarios on separate visits or restart between them.

- Select English, press 1 and type `Actually, I will not be home`. The agent switches to rescheduling and keeps any existing problem and landmark.
- Press 1 and send `Motor noise, near Metro gate, after 3 PM`. Groq extracts structured fields from the reply. When Groq is unavailable, local rules recognize common symptoms, landmarks and times, including several details in one message. The scheduler keeps constraints such as “after” even if the model returns only the clock time. Check `details`, `provider` and `understanding` on the call endpoint.
- Try `Near Metro gate`, then `4 PM`, then `What is the inspection fee?`. The agent answers from the FAQ and asks only for the missing appliance problem. Say `Actually, 2 PM` to correct the preference before giving the problem. Once all three details are present the server checks the schedule immediately. Use mock details only.
- Choose **No answer** at the opening prompt or send `There is a burning smell` to see a review reason. Five unclear attempts at a question also trigger review. An explicit `do not call me again` blocks restart for that customer.

## Phase 5 FAQ and demo prices

The [hybrid retriever](backend/semantic.py) uses local sentence embeddings for less obvious English questions. It ranks the closest FAQ examples by cosine similarity plus 0.25 times lexical overlap. A semantic score below 0.72 or a winning margin below 0.09 causes abstention. Explicit matches use a faster lexical path. Hindi and installations without model weights use compact bilingual concept vectors. These cover fewer paraphrases than a pretrained model.

To enable English MiniLM on a fresh machine, run the command below once after installing requirements. It downloads only the tokenizer and model weights to the Hugging Face cache. The app uses local NumPy inference and never downloads weights during calls. An existing cache works automatically. You can also point `SHRAMII_MINILM_DIR` at the folder containing both files.

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', allow_patterns=['tokenizer.json','model.safetensors'])"
```

The [fictional catalogue](backend/faq.py) covers inspection (₹199, excluding parts and repairs), free rescheduling, payment methods and slot enquiries. The graph retrieves English or Hindi answers using phrases and an inverse document frequency weighted overlap score. Ambiguous matches go to review. LangChain sends the selected policy and the question to Groq. The agent accepts a verbatim answer or routes an explicit abstention to review. An invalid rewrite or unavailable provider falls back to the catalogue. The pending question resumes after an answer. The latest call snapshot records the matching topic in `faq_source`. The same retrieval index works offline. It does not generate new prices or confirm available slots.

Try `How much is the inspection fee?` while entering a landmark. Then try `How much will the repair cost?` to see a human review case for an unknown estimate.

## Phase 6 scheduling

Try Sanjay Prasad on a fresh board. Select Confirm, describe the problem, then enter `Near Jayadeva Hospital, you can come at 1pm`. The agent keeps the landmark and offers the nearest two-hour window, preferring the current booking on a tie. Rescheduling excludes the current window. An offer does not reserve capacity. Accept with Yes or choose a time directly. Declining or interrupting expires the offer. The scheduler validates capacity again before committing.

Choose **View schedule** for three technicians, four two-hour windows each, and the waiting list. Click a name to open the associated call. The queue and schedule share one WebSocket subscription. They fetch the latest data on connection, after reconnecting and when the server reports a change. Idle dashboards do not poll. Cancelled visits remain in the queue for transcript review.

The simulator starts with ten provisional reservations. The [scheduler](backend/scheduling.py) prefers the existing technician and fits a complete window within the requested interval. Exact times must match a start at 09:00, 11:00, 14:00 or 16:00 IST. A reschedule requires a different start. The time picker disables full slots and marks the current reservation. Unsupported intervals prompt clarification. A spoken or typed request for a full slot leaves the reservation unchanged and opens a review with any alternatives shown in the reply. A successful move or cancellation offers the freed window to the first eligible waiting customer, provisionally. The customer must still confirm. No one is contacted.

PostgreSQL serializes scheduling decisions with a transaction advisory lock and enforces a unique technician, service date and hour. A transaction writes the booking, waiting list, response, snapshot and pending MongoDB event together. Memory mode uses the same scheduling policy for one process. Successful confirmation or cancellation clears obsolete booking reviews, while the MongoDB history remains available. Urgent cases still require review. Use a fresh memory run to replay these examples.

| Scenario | Example replies | Expected result |
| --- | --- | --- |
| Invalid key | 7 | Repeat menu and retain the input |
| Missed call | Choose **No answer** | Review for follow-up |
| Change of plans | 1, Actually I will not be home | Switch to rescheduling |
| Vague time | Come sometime after lunch, maybe | Ask for a specific time |
| Full window | Divya Nair, 3, Fan noise, Metro gate, 11 AM | Keep 9 AM and request review |
| Urgent problem | Burning smell | Immediate review |
| Unknown estimate | How much will the repair cost? | Review without quoting a price |
| Opt-out | Do not call me again | Block further calls to the customer |

For a successful move, use Divya on a fresh board with the same replies and **After 3 PM**. The 16:00 window becomes confirmed and Neha Jain receives the 09:00 vacancy. The waiting list drops from four to three.

## Phase 7 browser voice

Open **Simulate call** on localhost. Choose English or Hindi, then select **Record with Groq**. Allow microphone access and wait for **Speak now**. Use fictional details. Choose **Finish & transcribe** to send audio to FastAPI and Groq Whisper, or **Cancel** to discard it. Upload starts automatically after 20 seconds. The server accepts up to 2 MiB and does not save audio. Review or edit the transcript before pressing **Send**. You can always type instead.

**Read replies aloud** uses browser voices in the conversation language. **Mute replies** stops playback. Closing the dialog stops recording and playback.

Groq uses Whisper Large V3 for landmarks and Turbo for other steps. Only the language and current question type accompany the audio. The server adds a short, fixed vocabulary for landmarks or appliance parts. Review place names before sending.

## Phase 8 evaluation and submission

- [Three-minute narrated demo](docs/Shramii-Demo.mp4) includes the running dashboard, in-memory API results and database query examples.
- [Agent flow](docs/flow.md) and [booking platform integration design](docs/integration.md)
- [Eight case results](docs/results.md) and [ten bilingual JSONL examples](docs/training.jsonl)
- [Database schema](backend/migrations/001_visits.sql) and [schedule query](backend/queries/tomorrow.sql). See Phase 3 for the MongoDB queries.

From the repository root, with the development dependencies installed, run

```powershell
python -m backend.evaluate --write
python -m backend.trace_demo
```

The first command regenerates the results and validates the examples against the interpretation schema. The second rehearses two mock bookings locally. Neither command needs a paid model or database.

### LangSmith traces

Add `LANGSMITH_API_KEY` to the ignored `backend/.env` file. Optionally set `LANGSMITH_PROJECT` (default `shramii-demo`). Use a key with permission to write and read traces. The command checks project access before uploading the two fictional demo runs and prints workspace URLs after verifying the recorded outcomes.

For an HTTP 403, check that the token belongs to the intended organization. In **Settings → General**, copy the workspace ID into `LANGSMITH_WORKSPACE_ID` in `backend/.env`. Use the UUID, not the display name. If your workspace is outside the default US region, set `LANGSMITH_ENDPOINT` to its regional API endpoint. Rerun the command from the project root.

```powershell
python -m backend.trace_demo --upload
```

The 4 PM reschedule succeeds and promotes SR-2001. The 11 AM attempt hits a full slot. The evaluation wrapper raises `BookingFailed` to mark the unsuccessful booking in LangSmith. The application handles that case as a normal human handoff. Review both traces before sharing them through LangSmith with the evaluator. Workspace URLs may require authentication.

## Phase 9 verification

- [Successful booking in LangSmith](https://aws.smith.langchain.com/public/64776ef6-6fc1-4fad-9011-bb8e02de64f4/r) and [full-slot failure](https://aws.smith.langchain.com/public/0d6b1ed2-328b-45f0-9da3-d318f5c54cab/r). These two links are public and contain fictional data.
- For a separate live model check, run `python -m backend.trace_demo --groq`. Add `--upload` to send the trace to your own LangSmith workspace. The check uses an isolated FastAPI app and verifies Groq participation, the 4 PM reservation and waitlist promotion. It consumes API quota. New runs are private by default.
- [Three-minute demo](docs/Shramii-Demo.mp4) shows the speech sample at 0:24, LangSmith outcomes at 2:28, the PostgreSQL schema and results at 2:36, and a MongoDB document and handoff query at 2:48. The voice sample uses a synthetic microphone. Database results come from a separate seeded run.
- [Technical review guide](docs/review.md) covers a 20-minute walkthrough and the system's limits.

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
| GET | `/api/customers` | Mock customers and saved preferences, including four waiting customers at startup |
| GET | `/api/visits` | Mock visits including waiting list promotions |
| POST | `/api/speech/transcribe?language=en` | Raw WebM, MP4, Ogg or WAV audio. Use hi for Hindi. Returns a draft. |
| GET | `/api/technicians` | Three mock technicians |
| GET | `/api/calls/{visit_id}` | Current call or a version-zero preview |
| POST | `/api/calls/start` | Start or resume a call, or restart with `restart_version` |
| POST | `/api/calls/respond` | Validate a reply and return the updated conversation |
| WebSocket | `/api/ws/calls/{visit_id}` | Initial snapshot followed by updates for this visit |
| WebSocket | `/api/ws/roster` | Sends `roster.refresh` on connection and after roster changes |
| GET | `/api/schedule`, `/api/escalations` | Provisional and confirmed reservations, and review reasons |
| GET | `/api/waitlist` | Waiting customers in priority order |

For example, send `{"visit_id":"SR-1001"}` to the start endpoint. On a fresh server the version is 1. Send `{"visit_id":"SR-1001","version":1,"text":"Hindi"}` to the respond endpoint. Use the returned version for each subsequent reply. Sending `{"visit_id":"SR-1001","restart_version":2}` to start resets that call if version 2 is still current.

An unknown visit returns 404. Blank replies, inputs longer than 500 characters and malformed requests return 422. A stale version or a reply to an inactive call returns 409. Reload the current state and review the question before retrying. Never automatically replay a customer response. Logs record visit ID, step and version without logging the reply.

## Continuous integration and delivery

GitHub Actions checks the Python API, queue filters, TypeScript build and the client connection through the Vite proxy. A separate persistence job uses disposable Compose volumes to verify recovery across restarts, handoffs, opt-outs, cancellation, double-booking protection and the database launcher. Only enable SHRAMII_TEST_COMPOSE=1 against fresh disposable Compose databases. The browser check uses Chrome and Playwright on the CI runner. A successful frontend build on main produces a downloadable web artifact retained for 14 days. Serving it requires a running API and a reverse proxy for HTTP and WebSockets. There is no automatic public deployment.

## Delivery plan

Each change should be independently reviewable. Run the checks for the affected component before committing. Preserve commits when merging a milestone.

1. React, Vite, Tailwind CSS and shadcn/ui call queue.
2. FastAPI, REST, WebSocket updates and client integration.
3. PostgreSQL and MongoDB storage, waitlist data and double-booking protection.
4. LangGraph conversation routing, optional LangChain interpretation and human review.
5. Bilingual FAQ retrieval and grounded replies.
6. Technician scheduling, review cases and waitlist promotion.
7. Groq recording and spoken English and Hindi replies.
8. LangSmith tracing, eight assignment cases, ten JSONL examples, diagrams and demo.
9. Review resolution, date rollover, speech recovery, live model check and submission evidence.
