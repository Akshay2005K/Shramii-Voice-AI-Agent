# DoorStepAI technical review

## A 20-minute walkthrough

| Minutes | What to show | What to explain |
| --- | --- | --- |
| 0–2 | Call queue and technician board | Ten mock visits, three technicians, four waiting customers. All windows are two hours in Bengaluru time. |
| 2–5 | Open SR-1001 in two tabs. Select Hindi, confirm, then switch to English. | The language can change without losing details. One WebSocket carries call snapshots. A separate event tells the dashboard to refresh after a roster change. |
| 5–8 | Ask “Is the inspection free?” followed by “How much will the repair cost?” | Retrieval supplies the inspection fee and exclusions. The second question names no problem, so there is no price to look up. The agent asks a person to review instead of inventing one. “How much if it is not cooling?” does get a price from the list. |
| 8–11 | On a fresh SR-1003 request 11 AM. Press 3 for the next day, then 5 for none. Restart and request 4 PM. | Three technicians are busy at 11, so the agent lists the free slots, first for tomorrow, then for the day after. Turning down both keeps 9 AM and opens a review. At 4 a new reservation can be made. The former 9 AM window goes to the first eligible waiter, and the rebooking closes the review. |
| 11–14 | Show the SQL and MongoDB queries in the README. | PostgreSQL enforces slot uniqueness. The same transaction queues a versioned document. MongoDB delivery can retry without duplicating a version. |
| 14–17 | Show both linked traces and point out the `calling`, `details` and `decision` steps. | Explain the failed booking, the model's limited role and how the fallback works. |
| 17–20 | Show the eight cases, CI and integration diagram. | Discuss outage recovery, privacy, and what would change for a real booking platform. |

Use separate mock sessions for demonstrations that change the schedule. A conversation restart does not undo a booking. A fresh in-memory run restores the example data.

## Questions to rehearse

**Why use LangGraph?** Each reply follows a state-dependent route. A question interrupts detail collection, and after an answer the pending field is requested again. The saved call holds the durable state between graph invocations.

**What authority does Groq have?** It interprets language and extracts fields through a LangChain schema. Fields must be drawn from the reply. Explicit controls handle cancellation and opt-out. Scheduling and database writes stay in application code.

**Is this semantic RAG?** It is hybrid. Exact phrases and weighted word overlap run first over the ten entries in `faq.json`. Repair prices in `prices.json` are looked up first, by appliance and problem. If they find nothing, semantic similarity runs, using MiniLM embeddings for English when the weights are installed and concept patterns otherwise. The model then checks the retrieved entry, but only approved wording is sent. Unclear matches go to review.

**Where does the decision agent run?** It is the `decision` node in the graph. It reads the board and returns a plan with the slot, the waiting customer to promote and a one-line reason. Every other reply also gets a one-line reason, saved in MongoDB. It writes nothing. Saving commits the plan inside a PostgreSQL transaction, and only if the slot and waiting list are unchanged. If they changed, the graph decides again.

**Why not let the graph write to the database?** The plan, the call and the MongoDB document must be saved together or not at all. Keeping the write in one transaction guarantees that, and makes the node easy to test.

**What if a customer confirms and then drops off?** Pressing 1 does not confirm the slot. The agent asks for details first. Choosing No answer midway opens a "Details incomplete" review, and the reservation stays provisional.

**How do conflicting updates behave?** Two tabs can submit the same version. The first valid write advances it. The stale write gets HTTP 409 and must be reviewed against the current prompt. PostgreSQL separately enforces one technician per day and start time. Fixed disjoint windows make this sufficient for this demo.

**Why are there eleven reservations after starting with ten?** Moving a visit fills an open slot. Offering the freed slot to a waiter adds a provisional visit. The board has capacity for twelve. A provisional offer still needs confirmation.

**Why is the failed trace red?** The customer turned down every free slot, so the scheduler kept the reservation and opened human review. The evaluation wrapper raises BookingFailed to represent the unsuccessful booking. This does not crash the service. `trace_demo --upload` uses Groq for the details in both runs. The `--groq` check separately exercises FastAPI in memory.

**How do Hindi calls work?** Every call first asks for English or Hindi, using one voice for each. The key press becomes the same language reply that Text sends, and silence keeps the booking language. The agent is the same one that answers in Text. The phone program tells Whisper to listen for Hindi, rewrites times and prices as they are spoken, and uses a Windows Hindi voice. Safety phrases in Hindi, and English ones that Whisper writes in Hindi letters, still use rules. The keypad works in both languages, and times are read back before booking.

**What if a customer has a question on the phone?** During the call, the FAQ node answers it and the pending question is repeated. After the booking, the phone asks for questions and sends them to `/api/calls/ask`. That route saves no plan, so the schedule can't change. An unknown answer, an urgent phrase or a request to change the visit opens a review, and the booking stays.

**How does speech work?** Groq Whisper transcribes short recordings into editable drafts. No spoken phrase directly changes a booking.

**What happens when a slot is full?** The decision node returns an offer instead of a booking: the free hours and their day. They are saved on the call, so a key press maps to a slot. The slot is not held. When the customer chooses, the node checks it again, and if someone else took it, it offers what is left. A list is offered at most four times, so the call always ends.

**What stays unresolved?** A successful booking closes outdated scheduling, no-answer, incomplete-details and repeated-clarification cases. Safety incidents still need human attention. Call events preserve the previous decisions.

**What are the production limits?** This demo uses a single API worker, fictional data and local sessions. The default mode has no sign-in. The separate staff deployment in [operations](operations.md) adds sign-in through a gateway. The demo's Call button rings one test number only. Neither calls real customers or writes to a real booking platform. A production deployment needs authorized operators, consent, signed webhooks, a shared event channel and a retention policy. See [integration design](integration.md).
