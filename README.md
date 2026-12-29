# Shramii · Voice AI Agent

An internship assignment for confirming next-day appliance repairs. The simulator uses fictional customers only. It must never place real calls.

## Delivery plan

Each change should be independently reviewable. Run the checks for the affected component before committing. Preserve commits when merging a milestone.

1. Build a React, Vite, Tailwind CSS and shadcn/ui call queue with local mock data and automated checks.
2. Add FastAPI, PostgreSQL and MongoDB. Seed ten visits, three technicians and four waiting customers. Prevent duplicate technician slots.
3. Connect the calling and detail agents with LangGraph. Use LangChain for Hindi and English extraction.
4. Add FAQ retrieval, schedule decisions, waitlist promotion and human review.
5. Run the eight assignment cases, capture successful and failed LangSmith traces, and prepare the ten JSONL examples, diagrams and demo.

See the commit history for delivered changes. The list above describes planned work.
