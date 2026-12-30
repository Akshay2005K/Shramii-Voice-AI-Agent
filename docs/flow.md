# Repair visit flow

```mermaid
flowchart TD
  classDef agent fill:#dbeafe,stroke:#1d4ed8,color:#111
  A[Start or resume a mock visit] --> B{Saved language?}
  B -->|No, or a phone call| C[Offer English and Hindi]
  B -->|Yes| D[Play or display menu]
  C --> D
  D --> E[Keypad, typed reply or reviewed Groq transcript]
  E --> F{Understand intent}
  F -->|Language switch| L[Repeat current prompt in selected language]
  L --> E
  F -->|Wrong key, or a vague time at any step| U{Clarify: five unclear replies?}
  U -->|No| Q[Ask for clarification]
  Q --> E
  U -->|Yes| H[Human review with reason]
  F -->|FAQ| I[Rank approved policies by lexical and semantic similarity]
  I --> R{Confident match?}
  R -->|Yes| S[Answer and resume question]
  S --> E
  R -->|No| H
  F -->|Urgent, no answer, call ended early or agent request| H
  F -->|Opt out| O[Block future calls]
  O --> H
  F -->|1, 2, 3, a change of plan or a new time| G[Calling agent: record the choice]
  G -->|Cancel| T
  G -->|Confirm or reschedule| M
  F -->|Details or corrections| M[Detail agent: merge validated Groq fields and rule matches]
  M --> N{What is missing?}
  N -->|Problem, landmark or time| P[Ask only for the next missing detail]
  P --> E
  N -->|Complete| T{Decision agent: plan the schedule}
  N -->|Unsupported time| J[Offer closest eligible window when available]
  J --> E
  T -->|Slot full: list free slots, tomorrow then the day after| E
  T -->|Nothing suits| H
  T -->|Same slot| V[Reply with the decision and reason]
  T -->|Moved or cancelled| Y[Offer the vacancy to the first waiting customer]
  Y --> V
  V --> Z{Save: board unchanged?}
  Z -->|Yes| W[Commit schedule and call together]
  Z -->|No| F
  H --> S2[Save call and open review]
  class G,M,T agent
```

Each reply runs the graph once. Explicit controls and urgent phrases use rules. Groq can extract structured details, with local rules on failure. The three agents are shaded. Each reply is saved with a one-line reason. The decision agent plans without changing the schedule, and saving commits the plan only if nothing changed in between. Otherwise the graph runs again on fresh data. After a phone booking, `/api/calls/ask` runs the same graph for up to three questions. They reach only the FAQ, visit time and human review nodes, so the booking can't change. The call channel updates on each save. The roster channel refreshes the queue and board on relevant changes.
