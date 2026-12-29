# Shramii · Voice AI Agent

An Agentic AI confirming next-day appliance repairs. The simulator uses fictional customers only. It must never place real calls.

## Run the call queue

Use Node.js 22.12 or later in the 22.x series. From the repository root run

```sh
cd web
npm ci
npm test
npm run build
npm run dev
```

Open the local URL printed by Vite. Search by name, appliance, booking ID or area, select a visit and click **Simulate call**. This is a text simulation using mock data. It has no telephony, model or database connection.

## Try a bilingual conversation

1. Select **Aditi Rao** or **Meera Joshi**. Their bookings have no saved language, so the greeting asks in both languages. Arjun Sharma starts in Hindi and Divya Nair starts in English.
2. Type `Hindi mein baat kijiye` or choose **हिंदी**. Once the menu appears, use 1 to confirm, 2 to cancel or 3 to reschedule. The digits are reserved for booking decisions.
3. After confirming, type `My washing machine is leaking`. The agent asks for a landmark in English.
4. Choose **हिंदी** or type `हिंदी में बात कीजिए`. The agent repeats the landmark question in Hindi and keeps the existing problem and confirmation.
5. Reply `मेट्रो स्टेशन के पास`, then `After 3 PM`. The simulation finishes in English.

The detector uses Devanagari and common English and Romanized Hindi words. Short names, digits and mixed replies may be ambiguous. When uncertain, the simulator keeps the current language or repeats the bilingual greeting. The language buttons allow an explicit switch at any active step.

Each visit has its own in-memory transcript. Close and reopen the simulation to resume, or choose **Restart** to clear that visit and restore its original language setting. Refreshing the page clears all conversations. Simulated choices do not change the booking or save a new customer preference.

## Continuous integration and delivery

GitHub Actions installs locked dependencies, runs the queue tests, type-checks TypeScript and bundles the frontend on pushes and pull requests targeting main. A successful push to main also produces a downloadable build in Actions, named after the commit SHA and retained for 14 days. There is no automatic public deployment.

## Delivery plan

Each change should be independently reviewable. Run the checks for the affected component before committing. Preserve commits when merging a milestone.

1. Build a React, Vite, Tailwind CSS and shadcn/ui call queue with local mock data and automated checks.
2. Add FastAPI, PostgreSQL and MongoDB. Seed ten visits, three technicians and four waiting customers. Prevent duplicate technician slots.
3. Connect the calling and detail agents with LangGraph. Use LangChain for Hindi and English extraction.
4. Add FAQ retrieval, schedule decisions, waitlist promotion and human review.
5. Run the eight assignment cases, capture successful and failed LangSmith traces, and prepare the ten JSONL examples, diagrams and demo.

See the commit history for delivered changes. The list above describes planned work.
