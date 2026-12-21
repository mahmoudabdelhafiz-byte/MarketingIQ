# Marketing employee

A named AI colleague (for example "Nadia, Marketing employee") who works a daily shift on top of
the [campaign agent](campaign-drafts.md). It adds no new way to send email: every email still
waits for a person's approval in the campaign agent.

## The daily shift

`python -m marketingiq.jobs.run_marketing_employee` (cron every 15–30 minutes, beside the campaign
agent's line; see [cPanel Passenger deployment](cpanel-passenger.md)) starts at most one shift a
day per organization, on the employee's working days, after its shift hour in its own time zone.
A shift:

1. learns new rules from the team's rejection notes (each note once; the default
   "Rejected in the campaign agent" text is ignored);
2. starts one campaign-agent run: *Daily shift: contact N companies for <product>*, taking the
   products in turn, in the chosen countries, with the daily paid-credit cap (0 = free sources
   only, within the acting person's own monthly limit);
3. writes a report: what happened to the last shift's drafts, what waits for a person (drafts,
   replies, follow-ups) and today's plan.

`run_campaign_agent` then moves the run forward as usual. **Start today's shift now** on the page
starts one by hand (also on a day off), once per day.

The employee acts with the permissions of the admin who last saved its settings.

## Lessons

Rules come from rejection notes, from chat ("Remember: …") or are added on the page (at most 12,
newest kept). The first-email prompt (`campaign-email` v6) receives them as `reviewer_rules`:
style rules that are followed unless they conflict with the grounding rules, and never a source
of facts. Removing a rule takes effect on the next draft.

## Chat

* "Contact 3 companies for CardIQ in the UAE" starts a campaign-agent run (drafts only).
* "Remember: …" / "تذكر: …" adds a rule.
* Anything else is answered from the organization's data only: status, what waits for a person,
  the latest report, recent runs, rules and products. With AI configured the answer is worded by
  the decision-maker model setting (the cheapest one; prompt `employee-chat` v1), counted in the
  plan's AI allowance and in Costs; without AI, or if the call fails, a plain summary is given.

## Unifyri Office

**Make a key** on the page gives a key (shown once, stored as a hash). Unifyri Office uses it with
two endpoints:

| Endpoint | Use |
| --- | --- |
| `GET /api/v1/employee/office/status` | Name, title, state (`off`, `working`, `waiting_for_you`, `idle`), one-line activity and what waits for a person |
| `POST /api/v1/employee/office/chat` | `{"message", "asker"}` → `{"reply", "actions", "status"}` |

Both need the `X-Api-Key` header. A new key stops the old one.

## API (signed-in team)

`GET|PUT /api/v1/organizations/{org_id}/employee`, `POST …/employee/shift?force=true`,
`POST …/employee/chat`, `POST …/employee/lessons`, `DELETE …/employee/lessons/{index}`,
`POST …/employee/office-key`.
