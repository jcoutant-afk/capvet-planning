# 2027 Weekend Schedule

## People and specialities

Load the people and their specialities from `people.csv`. The CSV has `name` and
`specialities` columns; separate multiple specialities with semicolons.

## Scheduling rules

- Schedule each Saturday/Sunday weekend in 2027. Count each weekend once per person, even if they cover multiple specialities.

- A new holiday block starts on a Saturday and ends on the following Sunday (nine days). Each directly consecutive week after it starts on the Monday after the previous holiday period and ends on Sunday (seven days). People are unavailable for any weekend that overlaps a holiday period.

- For the yearly workday totals, count every Monday–Friday outside a person's saved holiday periods as a worked weekday.
- Count each assigned Saturday/Sunday weekend as two worked weekend days. Keep the assigned-weekend count separately, counting one weekend per person regardless of how many specialities they cover.

- Every weekend must have at least one available person covering equine, canine, and rural. A person qualified in multiple specialities can cover multiple specialities on the same weekend.

- Use the fewest people needed to cover all three specialities. Among valid minimum-size teams, balance weekend assignments as evenly as the coverage and availability constraints allow, and show each person's assigned-weekend count. Minimum staffing takes priority over exact equality; for example, a canine-only person may not be needed when a rural person also covers canine. If any weekend cannot be covered, report the affected date(s) instead of silently generating an incomplete schedule.

- The Python scheduler must be deterministic and reproducible for the same CSV and holiday data.

## Web page and persistence

- Provide a page for 2027 with an interactive timeline for holiday entry and the generated schedule.
- Show three consecutive months at a time. Previous/next controls move the displayed range by one month.
- Use only the Gantt-style timeline as the schedule view; do not show a separate speciality coverage calendar.
- Present the web page in French.
- In the timeline, show people as rows and every calendar day in the displayed three-month range as compact columns, including weekdays, so as many dates as possible fit onscreen. Keep date and weekday labels legible, with month boundaries visible. Use a consistent, distinct color per person; mark weekday work without a letter marker, holidays, and weekend assignments, and identify the specialities covered on assigned weekend days.
- Clicking any day in a person's row opens a confirmation menu for adding or removing a holiday week. A new holiday block begins on that week's Saturday and ends the following Sunday (nine days total); directly consecutive weeks begin on the next Monday and end Sunday (seven days total). Confirming removal deletes the selected period and makes the person available for it again. Holiday changes clear the saved schedule until it is regenerated.
- Holiday entries must be saved centrally so they remain available after reopening the page and are shared by everyone using the same hosted instance. Adding or removing a holiday invalidates the current schedule; users can generate it again.
- Persist generated schedule data centrally as well. The page can be reopened later to view the saved schedule.
- After generating a schedule, allow downloading a standalone, read-only French HTML page for public hosting. Include only weekend dates, assigned people, and covered specialities; exclude holiday entries and workday totals. Keep the scheduling app private.
- Show yearly workday totals for each person with weekday, assigned-weekend, and total-workday counts. Do not show a separate weekend-days total column.
- Run the Python app on one shared host for group access. Keep its SQLite database on that host and use a trusted network; the app does not provide user accounts.

## Files

- `people.csv`: staff and speciality input.
- `schedule.py`: Python app, deterministic scheduler, and SQLite-backed HTTP API.
- `schedule.html`: interactive three-month timeline and holiday-management page.
- `planning-public-week-ends-2027.html`: standalone public schedule downloaded from the app after generating assignments.

## Running and sharing

- Start locally with `python schedule.py`, then open `http://localhost:8000/`.
- For access from other devices on a trusted local network, start with `python schedule.py --host 0.0.0.0`. Share the host computer's network address and port 8000. Everyone must use the same running instance; it stores data in `schedule.sqlite3` beside the script.
- Download the public HTML from the app and upload that static file to a static web host. It contains staff names and weekend assignments, but no holiday entries or weekday totals. Do not expose the app itself to the public internet; it has no login or access control.
