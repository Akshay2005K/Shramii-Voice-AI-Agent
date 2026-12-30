# Assignment results

Each case starts with a fresh SR-1003 in memory. Groq and hosted tracing are disabled.
All eight preserve the original schedule and record each input. Every handoff creates a review.
Case 8 also verifies that a restart returns HTTP 409. No answer is a simulated event.

| Case | Customer turns | Verified outcome | Last agent reply |
| --- | --- | --- | --- |
| 1 | 7 | PASS · step = menu, clarification_count = 1 | Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule. |
| 2 | [no answer] | PASS · handoff = No answer | No answer recorded. Follow-up requested. |
| 3 | 1 → Actually, I will not be home | PASS · choice = reschedule, step = problem | I’ll collect the details for your new time. What’s wrong with your appliance? |
| 4 | 3 → Motor noise → Metro gate → Come sometime after lunch, maybe | PASS · step = time, clarification_count = 1 | Please choose a two-hour slot, for example 9 AM to 11 AM. What time slot would you prefer? |
| 5 | 3 → Motor noise → Metro gate → 11 AM | PASS · handoff = Requested slot full | I couldn't confirm that time. I've requested human review without changing the schedule. Currently open windows: 14:00–16:00, 16:00–18:00 IST. |
| 6 | There is a burning smell from the appliance | PASS · handoff = Urgent appliance issue | This sounds urgent. I've flagged it for human review. |
| 7 | How much will the repair cost? | PASS · handoff = Unknown repair price | I don't have a repair estimate. I've requested human review. |
| 8 | Do not call me again | PASS · handoff = Opt-out | We will not call you again. |
