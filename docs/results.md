# Assignment results

Each case starts with a fresh SR-1003 in memory. Groq and hosted tracing are disabled.
All eight preserve the original schedule and record each input. Every handoff creates a review.
Case 8 also verifies that a restart returns HTTP 409. No answer is a simulated event.

| Case | Customer turns | Verified outcome | One-line reason | Last agent reply |
| --- | --- | --- | --- | --- |
| 1 | 7 | PASS · step = menu, clarification_count = 1 | Wrong key 7. Menu repeated | Press 1 to confirm tomorrow’s visit, 2 to cancel, 3 to reschedule. |
| 2 | [no answer] | PASS · handoff = No answer | No answer | No answer recorded. Follow-up requested. |
| 3 | 1 → Actually, I will not be home | PASS · choice = reschedule, step = problem | Customer won't be home, so switched to rescheduling. Asked for the problem | I’ll collect the details for your new time. What’s wrong with your appliance? |
| 4 | 3 → Motor noise → Metro gate → Come sometime after lunch, maybe | PASS · step = time, clarification_count = 1 | No exact time given. Asked for a two-hour slot | Please choose a two-hour slot, for example 9 AM to 11 AM. What time slot would you prefer? |
| 5 | 3 → Motor noise → Metro gate → 11 AM | PASS · step = time, offer_hours = [14, 16] | Requested slot full. Offered 2 free | 11:00–13:00 is full tomorrow. Free slots tomorrow: press 1 for 14:00–16:00, 2 for 16:00–18:00, or 3 for the next day. |
| 6 | There is a burning smell from the appliance | PASS · handoff = Urgent appliance issue | Urgent appliance issue | This sounds urgent. Please stop using the appliance. If it's safe, switch it off and unplug it. I've flagged this for human review. |
| 7 | How much will the repair cost? | PASS · handoff = Unknown repair price | Unknown repair price | I don't have a repair estimate. I've requested human review. |
| 8 | Do not call me again | PASS · handoff = Opt-out | Opt-out | We will not call you again. |
