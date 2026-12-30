# Repair visit flow

```mermaid
flowchart TD
  A[Start or resume a mock visit] --> B{Saved language?}
  B -->|No| C[Offer English and Hindi]
  B -->|Yes| D[Play or display menu]
  C --> D
  D --> E[Keypad, typed reply or reviewed dictation]
  E --> F{Understand intent}
  F -->|Language switch| L[Repeat current prompt in selected language]
  L --> E
  F -->|Wrong key or vague time| U{Five unclear replies?}
  U -->|No| Q[Ask for clarification]
  Q --> E
  U -->|Yes| H[Human review with reason]
  F -->|FAQ| R{Approved answer?}
  R -->|Yes| S[Answer and resume question]
  S --> E
  R -->|No| H
  F -->|Urgent, no answer or agent request| H
  F -->|Opt out| O[Block future calls]
  O --> H
  F -->|Cancel| X[Release reservation]
  F -->|Confirm, reschedule or change of plan| G[Collect problem, landmark and time]
  G -->|Missing field| E
  G -->|Complete| T{Matching slot?}
  T -->|No| H
  T -->|Yes| V[Finalize technician and time]
  V -->|Moved| X
  V -->|Same slot| Z[Publish decision]
  X --> Y[Offer vacancy to first eligible waiter if present]
  Y --> Z
  H --> Z
```

Each reply runs the graph once. Explicit controls and urgent phrases use rules. Groq can extract structured details, with local rules on failure. The server checks the version and applies scheduling before publishing the final snapshot. The call channel updates on each save. The roster channel refreshes the queue and board on relevant changes.
