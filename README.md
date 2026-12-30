# DoorStepAI · Voice AI Agent

DoorStepAI calls customers of a home appliance repair service to confirm tomorrow's visit, collects the repair details in Hindi or English, and builds the technician schedule. It is a text and browser voice simulation with fictional data. An [optional phone line](#optional-phone-line) places and answers real test calls through Exotel.

| Brief | Where to look |
| --- | --- |
| Calling, detail and decision agents | [backend/agent.py](backend/agent.py), [flow diagram](docs/flow.md) |
| Scheduling rules | [backend/scheduling.py](backend/scheduling.py) |
| Model calls, prompts and structured output | [backend/understanding.py](backend/understanding.py) |
| FAQ and price list for RAG | [backend/faq.json](backend/faq.json), [backend/prices.json](backend/prices.json), [backend/faq.py](backend/faq.py), [backend/semantic.py](backend/semantic.py) |
| PostgreSQL schema and schedule query | [backend/migrations/001_visits.sql](backend/migrations/001_visits.sql), [backend/queries/tomorrow.sql](backend/queries/tomorrow.sql) |
| Integration design | [docs/integration.md](docs/integration.md) |
| Results for the 8 test cases | [docs/results.md](docs/results.md) |
| 10 JSONL training samples | [docs/training.jsonl](docs/training.jsonl) |
| 3 minute demo | [docs/DoorStepAI-Demo.mp4](docs/DoorStepAI-Demo.mp4) |
| Notes for the 20-minute review | [docs/review.md](docs/review.md) |

LangSmith traces, public and with fictional data: [successful booking](https://aws.smith.langchain.com/public/0631f71d-ccc2-488b-83f9-fa8bf51bb9e6/r/f025c634-6ba2-4154-becd-81f69d1730e5?start_time=2026-12-30T14%3A12%3A08.061968Z) and [failed booking, no slot suited the customer](https://aws.smith.langchain.com/public/ac38be75-6a64-44d0-98cb-9459d0a23a32/r/5fa33509-0703-48ff-95e8-b6bc72377186?start_time=2026-12-30T14%3A12%3A10.758583Z). The second shows `BookingFailed` on purpose.

## Setup

You need Python 3.10 or 3.11 and Node.js 22.12 or later in the 22.x series. Run this in PowerShell from the repository root.

```powershell
python -m venv .venv
$env:PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $env:PYTHON -m pip install -r backend/requirements-dev.txt
Copy-Item backend/.env.example backend/.env
cd web
npm.cmd ci
npm.cmd run dev
```

On Linux or macOS, activate the virtual environment and use `python3`, `cp` and `npm`.

Open the **Local** URL that Vite prints, normally [localhost:5173](http://localhost:5173). Select a visit and click **Text** to hold the conversation on screen. **Call** needs the [optional phone line](#optional-phone-line). This mode keeps everything in memory and needs no keys or databases. If port 8000 is taken, the launcher picks a free port and forwards to it.

On later runs, set `$env:PYTHON` again and run `npm.cmd run dev` from `web`.

### Optional keys

Add these to `backend/.env`, which Git ignores, then restart.

| Setting | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Groq interprets free text and transcribes speech. Without it, local rules handle every text reply. |
| `LANGSMITH_API_KEY` | Needed only to upload the two traces. |
| `LANGSMITH_WORKSPACE_ID`, `LANGSMITH_ENDPOINT` | Set these if LangSmith returns 403. Use the workspace UUID from **Settings → General**, and the regional endpoint if you are outside the default US region. |

### PostgreSQL and MongoDB

Start Docker Desktop, then run `npm.cmd run dev:db` from `web`. It starts both databases, creates the tables, adds the mock data and starts the app. `/api/health` should show `"storage":"database"`. Ctrl+C stops the app, and `docker compose stop` stops the databases. The data stays in Docker volumes.

On each start, this command moves the untouched mock day to tomorrow in Bengaluru. Set `$env:SHRAMII_ROLL_DEMO_DATE='0'` to keep fixed dates. Use fictional data only, because the local databases use demo credentials.

## The agents

Each customer reply runs the LangGraph graph once. The saved call is the state between replies.

1. **Calling agent** (`calling`) handles 1 to confirm, 2 to cancel and 3 to reschedule. Every reply is saved, including no answer and a wrong key.
2. **Detail agent** (`details`) collects the problem, landmark and time in any order, as structured JSON. It asks only for what is missing.
3. **Decision agent** (`decision`) runs when the details are complete or the visit is cancelled. It assigns a technician and slot, offers a freed slot to the first waiting customer, and gives a one-line reason. If the requested slot is full, it offers the free ones, and it routes to a human if none of them suit.

Other nodes understand the reply, answer FAQ questions, ask for clarification and hand off to a human.

- **Safety and consent use rules, not the model.** Burning smells, fire, shocks and "do not call me" are matched before any model call.
- **The model never books.** Groq (`openai/gpt-oss-20b`, through LangChain) only extracts the intent and details. Each extracted detail must appear in the customer's own words. If Groq fails or is rate limited, local rules handle the same reply.
- **"Confirmed" means the slot is held.** After 1, the agent asks for the details first. **No answer** at any step ends the call and creates a follow-up for a human.
- **Five unclear replies** to a question also go to a human.

A human reviewer opens **Reviews** and presses **Review case**, which assigns the case to them and shows the transcript. They write what they did and press **Mark as done**. This does not change the booking or lift an opt-out.

### Scheduling rules

There are three technicians and four two-hour windows, starting at 09:00, 11:00, 14:00 and 16:00 IST. The ten starting reservations are provisional until the customer completes the call. A reschedule must move to a different start time. An exact time must match a window start, and a range must contain a whole window. For other times the agent offers the nearest open window and waits for a yes.

If the requested slot is full, the agent reads out tomorrow's free slots as a numbered list. The customer presses a number or names a time. If none suit, or tomorrow has none left, it offers the day after tomorrow in the same way. If nothing suits then either, the original booking stays and the case goes to a human as **No suitable slot**. So does a fifth request for a list. Asking for "the day after tomorrow, 9 AM" also works. Text and Call behave the same.

When a visit moves to the next day, its slot for tomorrow goes to the waiting list. The **Schedule** page has a button for each day.

The decision agent makes a plan without changing anything. Saving applies it only if the slot and waiting list are still the same. If another call got there first, the graph decides again on fresh data.

### FAQ and price list

[faq.json](backend/faq.json) holds ten entries with example questions and approved answers in English and Hindi. [prices.json](backend/prices.json) lists repair prices for two or three common problems of each appliance. All prices are made up.

Retrieval first tries exact phrases and weighted word overlap, then semantic similarity. If there is no clear match, the agent says it doesn't know and passes the question to a human. A price question that names a listed problem, such as "How much if the fridge is not cooling?", gets its price. "How much does it cost?" gets the inspection fee. "How much will the repair cost?" names no problem, so it goes to a human, as does a problem that isn't listed. These price questions use rules only. For the other entries, Groq may confirm that an entry answers the question, but only the approved wording is sent.

Semantic search uses MiniLM sentence embeddings for English when the weights are on your machine. Otherwise, and for Hindi, it uses a small set of concept patterns. To download the weights once:

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', allow_patterns=['tokenizer.json','model.safetensors'])"
```

## Why two databases

- **PostgreSQL** holds customers, visits, technicians, the waiting list, call responses and the schedule. These records have fixed fields and depend on each other, so they need relations, constraints and transactions. A unique constraint on technician, date and hour means the same slot cannot be booked twice, even if two calls finish together.
- **MongoDB** holds call transcripts, extracted JSON and agent decision logs. Each conversation has a different length and different fields, and is read as one document, so a flexible document fits better than many tables.

PostgreSQL saves the call and a pending MongoDB document in one transaction. The app delivers the document within about five seconds and retries if MongoDB is down.

Tomorrow's schedule by technician, from the repository root:

```powershell
Get-Content backend/queries/tomorrow.sql | docker compose exec -T postgres psql -U shramii -d shramii
```

For MongoDB, start SR-1001 on a fresh database and enter `Hindi mein baat kijiye`, `1`, `Motor noise`, then `human`. Then open `docker compose exec mongo mongosh shramii`:

```js
// One saved document
db.call_events.findOne({ _id: "SR-1001:5" })
// Cases sent to a human
db.call_events.find({ human_handoff: true }, { visit_id: 1, decision: 1, extracted: 1 })
```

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

## Test cases

Try these in the simulator. Restart `npm.cmd run dev` for a fresh board. The visit is Divya Nair (SR-1003), who has the 9 AM slot.

| Case | Replies | Result |
| --- | --- | --- |
| 1. Wrong key | 7 | Repeats the menu and saves the input |
| 2. No answer | **No answer** | Human follow-up |
| 3. Change of plan | 1, Actually, I will not be home | Switches to rescheduling |
| 4. Vague time | 3, Motor noise, Metro gate, Come sometime after lunch, maybe | Asks for a specific slot |
| 5. Full slot | 3, Motor noise, Metro gate, 11 AM | Keeps 9 AM and offers 2 PM, 4 PM or the next day |
| 6. Burning smell | There is a burning smell from the appliance | Urgent human review |
| 7. Unknown cost | How much will the repair cost? | Quotes no price, human review |
| 8. Opt-out | Do not call me again | Blocks further calls |

To reach a human in case 5, turn down both lists: 3, then 5. For a successful move, use the case 5 replies with **4 PM** instead. Divya is confirmed for 16:00 and Neha Jain is offered the free 9 AM slot.

Run the checks from the repository root:

```powershell
python -m pytest -q backend/tests
python -m backend.evaluate --write
```

The second command replays all 8 cases, rewrites [docs/results.md](docs/results.md) and checks the JSONL samples against the extraction schema. For the web app, run `npm.cmd test`, `npm.cmd run test:integration` and `npm.cmd run build` from `web`.

## LangSmith traces

```powershell
python -m backend.trace_demo            # local rehearsal, no keys, nothing uploaded
python -m backend.trace_demo --upload   # needs the Groq and LangSmith keys
```

The upload makes one booking that succeeds at 4 PM and one that fails because 11 AM is full and the customer turns down every other slot, both with Groq interpreting the details. It prints a private link for each. The app treats this as a normal handoff. The script raises `BookingFailed` so the run shows as failed in LangSmith. Check both traces, then make them public in LangSmith to share them.

`python -m backend.trace_demo --groq` runs one live booking through the full API instead.

## Browser voice

In the **Text** window, choose **Record with Groq**, speak, then **Finish & transcribe**. Groq Whisper returns text that you can edit before pressing **Send**. Recordings stop after 20 seconds and are not saved. **Read replies aloud** uses the browser's voices. Speech needs a Groq key.

## Optional phone line

The **Call** button makes DoorStepAI ring the customer and hold the same conversation by phone. The rest of the app works without it. The customers are fictional, so [backend/phone.py](backend/phone.py) only ever rings the one number in `PHONE_ALLOWED_CALLER`.

1. Install [ngrok](https://ngrok.com/download/windows) and add its free authtoken.
2. In `backend/.env`, set these. Never share them.

   | Setting | Where to find it |
   | --- | --- |
   | `GROQ_API_KEY` | Groq console. It turns speech into text. |
   | `PHONE_ALLOWED_CALLER` | Your own phone number. An Exotel trial account may only ring numbers it has verified. |
   | `EXOTEL_API_KEY`, `EXOTEL_API_TOKEN`, `EXOTEL_SID` | Exotel, Settings > API Settings |
   | `EXOTEL_NUMBER` | Your Exotel number |
   | `EXOTEL_FLOW_ID` | The ID of the flow from step 4, under App Bazaar > My Apps |
   | `PHONE_LINK_SECRET` | The program prints this line on its first run. Saving it keeps the link the same. |
   | `PHONE_ENGLISH_VOICE` | Optional. Another installed Windows voice for English, such as `Heera`. |

3. Start the app, then run this in a second window from the repository root:

   ```powershell
   python -m backend.phone
   ```

4. In Exotel's App Bazaar, make a flow with **Voicebot**, then **Hangup**. Paste the printed `wss://` URL into Voicebot and save.
5. Select a customer and click **Call**. Answer your phone and press 1 for English or 2 for Hindi. Then press 1, 2 or 3 for the menu, and speak the problem, landmark and time after each beep. DoorStepAI reads the time back, and 1 accepts it.
6. Once the visit is booked, ask up to three questions, such as "How much is the inspection?" Say "no", stay silent or hang up to finish.

**For calls in Hindi**, install the free Windows voice once: press **Windows + Ctrl + N**, choose **Add legacy voices**, then **Add voices**, and pick **Hindi (India)**. Restart the computer, then run `python -m backend.voice` to list the voices and hear a Hindi sentence. If no Hindi voice is listed, run this in PowerShell as administrator and restart again:

```powershell
Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~hi-IN~0.0.1.0"
```

Without the voice, calls skip the language question and use English, and **Call** is disabled for customers who booked in Hindi.

Every call asks for a language first. If the caller presses nothing for five seconds, it uses the customer's booking language, or English if none is saved. Saying "Hindi please" or "English please" also changes the language later in the call. Other words don't, because an English word in a Hindi sentence is common.

If Call is disabled, the reason is written below it. A busy or unanswered phone opens the **No answer** follow-up. If Exotel refuses the call, its reason is shown and the visit stays unchanged. A call restarts an unfinished text conversation once the customer answers.

You can also assign the Exotel number to the flow and ring it yourself. Those calls are about Sanjay Prasad (SR-1008), or the visit given with `--visit`. Use `--app` if the app isn't on port 8000.

Exotel streams the call audio through ngrok. Groq Whisper turns each reply into text, the existing `/api/calls` routes answer it, and a built-in Windows voice ([backend/voice.py](backend/voice.py)) reads the answer in the chosen language. If a reply is silent or unclear, DoorStepAI asks again. Questions work at any step and are answered from the [FAQ](#faq-and-price-list). If one after the booking has no answer there, it goes to **Reviews** and the booking stays confirmed. Hanging up before the booking, or three failed tries in a row, sends **No answer**. Only the phone program is public, behind a secret address, and it refuses other callers. Audio is not saved.

## API

Interactive documentation is at [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) while the app runs.

| Method | Route | Result |
| --- | --- | --- |
| GET | `/api/health` | Service health and storage mode |
| GET | `/api/customers`, `/api/visits`, `/api/technicians`, `/api/waitlist` | Mock data |
| GET | `/api/schedule`, `/api/escalations` | Reservations and open human cases |
| GET | `/api/calls/{visit_id}` | Current call |
| POST | `/api/calls/start` | Start, resume, or restart with `restart_version` |
| POST | `/api/calls/respond` | Send a reply with the current `version` |
| POST | `/api/calls/ask` | Ask a question after the booking. It cannot change the schedule. |
| GET, POST | `/api/reviews` | List, claim, release or resolve cases |
| POST | `/api/speech/transcribe?language=en` | Transcribe audio |
| GET | `/api/phone/{visit_id}` | Whether this visit can be called, and the call's progress |
| POST | `/api/phone/call` | Ask the phone program to ring the customer |
| WebSocket | `/api/ws/calls/{visit_id}`, `/api/ws/roster` | Live updates |

A reply with an old `version` returns 409, so two open tabs cannot overwrite each other. An unknown visit returns 404 and an invalid request returns 422.

## Limits

- It calls about one day of visits. Customers can move to the day after, but no further. It runs one API worker.
- No customer is contacted. The optional phone line only calls, and only answers, one allowed number. An offered waiting-list slot is provisional until that customer confirms.
- Closing the browser mid-call does not flag the visit. Use **No answer** to record that the customer dropped off.
- The default mode has no sign-in, so keep it on localhost. [Operations and staging](docs/operations.md) covers the separate staff deployment with sign-in.
