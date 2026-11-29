# 2027 Schedule

## People and competences

Read `people.csv` before generating the schedule. Its columns are:

- `name`: person's name.
- `competence jour`: weekday competence or competences.
- `competence week end`: competence or competences used for Sunday and national public-holiday duties.
- `temps partiel`: optional recurring day off. Use a French weekday from Monday through Saturday, optionally followed by `matin` or `après-midi`. A full day off means 80%; a half-day off means 90%; a blank or missing value means 100%. A half-day off counts as 0.5 worked day.

Separate multiple competences with semicolons. Weekday competences appear on weekday timeline cells; Sunday and public-holiday duties use weekend competences. The app also accepts the former CSV column headings.

## Scheduling rules

See the French rules in `regles.md`.

## Web page and persistence

- Provide a French 2027 page with an interactive Gantt-style timeline and generated Sunday and national public-holiday duties.
- Show three consecutive months at a time; previous/next controls move the range by one month.
- Use only the timeline schedule view; do not show a separate competence coverage calendar.
- Show people as rows and every date in the displayed three-month range as compact columns, including weekdays. Keep labels legible and month boundaries visible.
- Use a distinct, consistent color per person. Show weekday and duty competences, recurring weekly rest, national public holidays, personal days off, and generated duty assignments.
- Clicking a person's date immediately toggles that date between off and worked, overriding recurring weekly rest for that date. A worked national public holiday is counted with Sundays and public holidays, not with Monday–Saturday workdays.
- Date toggles are independent except when all five Monday–Friday dates for one person are explicitly set to NT. Then the preceding and following weekends are also set to NT and remain so until manually changed.
- Save day-status changes and generated duties centrally. Any day-status change or people.csv change clears the saved schedule; generate it again after changing dates or staff data. Generation replaces manually marked public-holiday work.
- Generate duties for every Sunday and national public holiday, assigning exactly two people whose combined weekend competences cover equine, canine, and rurale. A public holiday that falls on Sunday shares that date's single assignment. Toggling a date does not create a manual duty.
- Show yearly counters for Monday–Saturday worked days, assigned duties, and Sundays plus public holidays worked. Exclude national holidays from the Monday–Saturday counter and count a public-holiday Sunday only once in the third counter.
- Allow downloading a standalone, read-only French HTML schedule for public hosting. Include Sunday and public-holiday dates, assigned people, and covered competences. Exclude day-status records and totals. Keep the scheduling app private.
- Run the Python app on one shared host with its SQLite database on that host and use a trusted network; the app has no user accounts.

## Files

The scheduler must be deterministic and reproducible for the same CSV and day-status data.

- `people.csv`: names, weekday and weekend competences, and optional recurring day off.
- `schedule.py`: Python app, deterministic scheduler, and SQLite-backed HTTP API.
- `schedule.html`: interactive three-month timeline and day-status management page.
- `readme.md`: French scheduling rules.
- `planning-public-2027.html`: standalone public schedule downloaded after generating assignments.

## Running and sharing

- Start locally with `python schedule.py`, then open `http://localhost:8000/`.
- For access from other devices on a trusted local network, start with `python schedule.py --host 0.0.0.0`. Share the host computer's network address and port 8000. Everyone must use the same running instance; it stores data in `schedule.sqlite3` beside the script.
- Download the public HTML from the app and upload that static file to a static web host. It contains staff names and Sunday/public-holiday assignments, but no day statuses or workday totals. Do not expose the app itself to the public internet; it has no login or access control.
