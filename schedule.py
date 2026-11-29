import argparse
import csv
import hashlib
from html import escape
import itertools
import json
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "schedule.sqlite3"
PEOPLE_FILE = BASE_DIR / "people.csv"
PAGE_FILE = BASE_DIR / "schedule.html"
YEAR = 2027
SPECIALITIES = ("equine", "canine", "rurale")
SPECIALITY_LABELS = {"equine": "Equine", "canine": "Canine", "rurale": "Rurale"}
FRENCH_WEEKDAY_NUMBERS = {
    "lundi": 0,
    "mardi": 1,
    "mercredi": 2,
    "jeudi": 3,
    "vendredi": 4,
    "samedi": 5,
}
FRENCH_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)
FRENCH_PUBLIC_HOLIDAYS = {
    "2027-01-01": "Jour de l’An",
    "2027-03-29": "Lundi de Pâques",
    "2027-05-01": "Fête du Travail",
    "2027-05-06": "Ascension",
    "2027-05-08": "Victoire 1945",
    "2027-05-17": "Lundi de Pentecôte",
    "2027-07-14": "Fête nationale",
    "2027-08-15": "Assomption",
    "2027-11-01": "Toussaint",
    "2027-11-11": "Armistice",
    "2027-12-25": "Noël",
}


def parse_off(value, person_name):
    value = (value or "").strip().casefold()
    if not value:
        return None

    value = unicodedata.normalize("NFKD", value)
    value = "".join(character for character in value if not unicodedata.combining(character))
    parts = value.replace("-", " ").split()
    weekday_name = parts[0].strip()
    if weekday_name not in FRENCH_WEEKDAY_NUMBERS:
        raise ValueError(f"Jour de repos invalide pour {person_name}")
    if len(parts) == 1:
        part = "full"
    elif " ".join(parts[1:]) in ("am", "m", "matin"):
        part = "morning"
    elif " ".join(parts[1:]) in ("pm", "apres midi"):
        part = "afternoon"
    else:
        raise ValueError(f"Période de repos invalide pour {person_name}; indiquez matin ou après-midi")

    return {"weekday": FRENCH_WEEKDAY_NUMBERS[weekday_name], "part": part}


def parse_specialities(value, person_name, field_name):
    aliases = {"rurale": "rurale"}
    specialities = [
        aliases.get(item.strip().casefold(), item.strip().casefold())
        for item in (value or "").split(";")
        if item.strip()
    ]
    if not specialities:
        raise ValueError(f"{field_name} is required for {person_name}")
    if any(item not in SPECIALITIES for item in specialities):
        raise ValueError(f"Unknown {field_name} for {person_name}")
    return specialities


@contextmanager
def database(path=None):
    if path is None:
        path = DATABASE
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def load_people():
    with PEOPLE_FILE.open(newline="", encoding="utf-8") as source:
        rows = csv.DictReader(source)
        competence_fields = ["name", "competence jour", "competence week end", "temps partiel"]
        competence_fields_without_part_time = competence_fields[:-1]
        legacy_weekday_fields = ["name", "specialite jour", "specialite week end", "temps partiel"]
        legacy_weekday_fields_without_part_time = legacy_weekday_fields[:-1]
        legacy_fields = ["name", "specialities"]
        if rows.fieldnames not in (
            competence_fields,
            competence_fields_without_part_time,
            legacy_weekday_fields,
            legacy_weekday_fields_without_part_time,
            legacy_fields,
            legacy_fields + ["off"],
        ):
            raise ValueError(
                "people.csv must use name,competence jour,competence week end and an optional temps partiel column"
            )
        uses_weekday_fields = rows.fieldnames in (
            competence_fields,
            competence_fields_without_part_time,
            legacy_weekday_fields,
            legacy_weekday_fields_without_part_time,
        )
        uses_competence_fields = rows.fieldnames in (
            competence_fields,
            competence_fields_without_part_time,
        )
        weekday_field = "competence jour" if uses_competence_fields else "specialite jour"
        weekend_field = "competence week end" if uses_competence_fields else "specialite week end"
        people = []
        names = set()
        for row in rows:
            name = (row.get("name") or "").strip()
            if not name or name in names:
                raise ValueError("Each CSV row needs a unique name")
            weekday_specialities = parse_specialities(
                row[weekday_field] if uses_weekday_fields else row["specialities"],
                name,
                "weekday competence",
            )
            weekend_specialities = parse_specialities(
                row[weekend_field] if uses_weekday_fields else row["specialities"],
                name,
                "weekend competence",
            )
            names.add(name)
            people.append({
                "name": name,
                "weekday_specialities": weekday_specialities,
                "weekend_specialities": weekend_specialities,
                "off": parse_off(
                    row.get("temps partiel") if uses_weekday_fields else row.get("off"),
                    name,
                ),
            })
    if not people:
        raise ValueError("people.csv contains no people")
    return people


def initialize_database():
    with database() as connection:
        assignment_table = connection.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type = 'table' AND name = 'assignments'"""
        ).fetchone()
        if not assignment_table:
            connection.execute(
                """CREATE TABLE assignments (
                    duty_date TEXT NOT NULL,
                    person TEXT NOT NULL,
                    specialities TEXT NOT NULL,
                    PRIMARY KEY (duty_date, person)
                )"""
            )
        else:
            assignment_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(assignments)")
            }
            if "weekend" in assignment_columns and "duty_date" not in assignment_columns:
                legacy_assignments = connection.execute(
                    "SELECT weekend, person, specialities FROM assignments"
                ).fetchall()
                connection.execute("ALTER TABLE assignments RENAME TO legacy_assignments")
                connection.execute(
                    """CREATE TABLE assignments (
                        duty_date TEXT NOT NULL,
                        person TEXT NOT NULL,
                        specialities TEXT NOT NULL,
                        PRIMARY KEY (duty_date, person)
                    )"""
                )
                for row in legacy_assignments:
                    sunday = date.fromisoformat(row["weekend"]) + timedelta(days=1)
                    connection.execute(
                        """INSERT INTO assignments (duty_date, person, specialities)
                           VALUES (?, ?, ?)""",
                        (sunday.isoformat(), row["person"], row["specialities"]),
                    )
                connection.execute("DROP TABLE legacy_assignments")
            elif "duty_date" not in assignment_columns:
                raise ValueError("Unsupported assignments table schema")
        connection.execute(
            """CREATE TABLE IF NOT EXISTS public_holiday_work (
                id INTEGER PRIMARY KEY,
                person TEXT NOT NULL,
                holiday_date TEXT NOT NULL,
                UNIQUE (person, holiday_date)
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS day_status_overrides (
                person TEXT NOT NULL,
                day_date TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('off', 'worked')),
                PRIMARY KEY (person, day_date)
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS app_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )"""
        )
        legacy_holidays = connection.execute(
            """SELECT 1 FROM sqlite_master
               WHERE type = 'table' AND name = 'holidays'"""
        ).fetchone()
        if legacy_holidays:
            rows = connection.execute(
                "SELECT person, start_date, end_date FROM holidays"
            ).fetchall()
            year_start = date(YEAR, 1, 1)
            year_end = date(YEAR, 12, 31)
            for row in rows:
                start = max(date.fromisoformat(row["start_date"]), year_start)
                end = min(date.fromisoformat(row["end_date"]), year_end)
                current = start
                while current <= end:
                    connection.execute(
                        """INSERT OR IGNORE INTO day_status_overrides
                           (person, day_date, status) VALUES (?, ?, 'off')""",
                        (row["person"], current.isoformat()),
                    )
                    current += timedelta(days=1)
            connection.execute("DROP TABLE holidays")
            connection.execute("DELETE FROM assignments")


def ensure_people_data_current(people):
    fingerprint = hashlib.sha256(
        json.dumps(people, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    with database() as connection:
        previous = connection.execute(
            "SELECT value FROM app_metadata WHERE key = 'people_fingerprint'"
        ).fetchone()
        if not previous or previous["value"] != fingerprint:
            connection.execute("DELETE FROM assignments")
            connection.execute(
                """INSERT OR REPLACE INTO app_metadata (key, value)
                   VALUES ('people_fingerprint', ?)""",
                (fingerprint,),
            )


def year_weekends():
    current = date(YEAR, 1, 1)
    while current.weekday() != 5:
        current += timedelta(days=1)
    while current.year == YEAR:
        yield current
        current += timedelta(days=7)


def generate_schedule(people, day_status_overrides=()):
    day_status = {
        (row["person"], row["day_date"]): row["status"]
        for row in day_status_overrides
    }

    duty_dates = {
        saturday + timedelta(days=1)
        for saturday in year_weekends()
    }
    duty_dates.update(date.fromisoformat(holiday_date) for holiday_date in FRENCH_PUBLIC_HOLIDAYS)

    duty_options = []
    uncovered = []
    for duty_date in sorted(duty_dates):
        duty_date_value = duty_date.isoformat()
        available = [
            person for person in people
            if day_status.get((person["name"], duty_date_value)) != "off"
            and (
                day_status.get((person["name"], duty_date_value)) == "worked"
                or duty_date_value not in FRENCH_PUBLIC_HOLIDAYS
                or not person.get("off")
                or duty_date.weekday() != person["off"]["weekday"]
            )
        ]
        teams = [
            team for team in itertools.combinations(available, 2)
            if all(any(speciality in member["weekend_specialities"] for member in team)
                   for speciality in SPECIALITIES)
        ]
        if not teams:
            uncovered.append(duty_date_value)
        else:
            duty_options.append((duty_date, teams))

    if uncovered:
        raise ValueError(
            "Aucune équipe disponible ne peut assurer les dimanches et jours fériés suivants : "
            + ", ".join(uncovered)
        )

    counts = {person["name"]: 0 for person in people}
    schedule = []
    for duty_date, teams in sorted(duty_options, key=lambda item: (len(item[1]), item[0])):
        def score(team):
            projected = counts.copy()
            for member in team:
                projected[member["name"]] += 1
            return (
                max(projected.values()),
                sum(value * value for value in projected.values()),
                tuple(sorted(projected.values(), reverse=True)),
                tuple(member["name"] for member in team),
            )

        chosen = min(teams, key=score)
        for member in chosen:
            counts[member["name"]] += 1
        schedule.append({
            "date": duty_date.isoformat(),
            "assignments": [
                {"person": member["name"], "specialities": member["weekend_specialities"]}
                for member in chosen
            ],
        })
    return sorted(schedule, key=lambda item: item["date"])


def calculate_workday_totals(people, schedule, public_holiday_work=(), day_status_overrides=()):
    day_status = {
        (row["person"], row["day_date"]): row["status"]
        for row in day_status_overrides
    }
    night_duties = {person["name"]: 0 for person in people}
    sundays_and_holidays_worked = {person["name"]: set() for person in people}
    for duty in schedule:
        for assignment in duty["assignments"]:
            if assignment["person"] in night_duties:
                night_duties[assignment["person"]] += 1
                sundays_and_holidays_worked[assignment["person"]].add(duty["date"])

    public_holidays_worked = {person["name"]: set() for person in people}
    for entry in public_holiday_work:
        if entry["person"] in public_holidays_worked:
            public_holidays_worked[entry["person"]].add(entry["holiday_date"])

    schedule_generated = bool(schedule)
    totals = []
    for person in people:
        weekday_days = 0
        off = person.get("off")
        current = date(YEAR, 1, 1)
        last_day = date(YEAR, 12, 31)
        while current <= last_day:
            override = day_status.get((person["name"], current.isoformat()))
            if current.weekday() < 6 and current.isoformat() not in FRENCH_PUBLIC_HOLIDAYS:
                if override == "worked":
                    weekday_days += 1
                elif override != "off":
                    if off and current.weekday() == off["weekday"]:
                        if off["part"] != "full":
                            weekday_days += 0.5
                    else:
                        weekday_days += 1
            current += timedelta(days=1)

        work_percentage = 100 if not off else (80 if off["part"] == "full" else 90)
        totals.append({
            "person": person["name"],
            "work_percentage": work_percentage,
            "weekday_days": weekday_days,
            "night_duties": night_duties[person["name"]] if schedule_generated else None,
            "sundays_and_holidays_worked": len(
                sundays_and_holidays_worked[person["name"]]
                | public_holidays_worked[person["name"]]
            ),
        })
    return totals


def render_public_schedule(people, schedule):
    person_indices = {person["name"]: index % 8 for index, person in enumerate(people)}
    assigned_names = {
        assignment["person"]
        for duty in schedule
        for assignment in duty["assignments"]
    }

    parts = [
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>Planning public des gardes du dimanche et des jours fériés 2027</title>',
        """<style>
        :root { color-scheme: light; font: 16px/1.5 system-ui, sans-serif; color: #23332f; background: #f5f8f6; }
        body { max-width: 1200px; margin: 2rem auto; padding: 0 1rem; }
        h1, h2 { color: #174b43; }
        .months { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; }
        section { padding: 1rem; border: 1px solid #d5e0dc; border-radius: 8px; background: white; }
        table { width: 100%; border-collapse: collapse; }
        th, td { padding: .55rem; border-bottom: 1px solid #d5e0dc; text-align: left; vertical-align: top; }
        th { background: #edf4f1; }
        .people { display: flex; flex-wrap: wrap; gap: .35rem; margin: 0; padding: 0; list-style: none; }
        .badge { display: inline-block; padding: .12rem .45rem; border: 1px solid; border-radius: 999px; font-size: .9rem; font-weight: 600; white-space: nowrap; }
        .c0 { color: #174b72; background: #dceeff; border-color: #9dc9ed; }
        .c1 { color: #713e12; background: #ffecd2; border-color: #e8c18d; }
        .c2 { color: #5c3475; background: #f0e2fa; border-color: #c9a8e0; }
        .c3 { color: #1d5b3b; background: #ddf4e5; border-color: #9bcdaa; }
        .c4 { color: #853b3b; background: #fbe4e2; border-color: #e6aaa5; }
        .c5 { color: #275b61; background: #dcf2f1; border-color: #9ecfcd; }
        .c6 { color: #654d13; background: #f6f0d7; border-color: #d8c77d; }
        .c7 { color: #4c5265; background: #e7e9f1; border-color: #b7bdd0; }
        .legend { display: flex; flex-wrap: wrap; gap: .5rem; margin: 1rem 0; padding: 0; list-style: none; }
        @media (max-width: 760px) { .months { grid-template-columns: 1fr; } }
        @media print { body { max-width: none; margin: 0; } .months { grid-template-columns: repeat(2, 1fr); } section { break-inside: avoid; } }
        </style></head><body>""",
        "<header><h1>Planning public des gardes du dimanche et des jours fériés 2027</h1>",
        "<p>Version en lecture seule contenant les affectations des dimanches et des jours fériés nationaux.</p></header>",
        '<ul class="legend" aria-label="Légende des personnes">',
    ]

    for index, person in enumerate(people):
        if person["name"] in assigned_names:
            parts.append(
                f'<li><span class="badge c{index % 8}">{escape(person["name"])}</span></li>'
            )
    parts.append("</ul><main class=\"months\">")

    for month_index, month_name in enumerate(FRENCH_MONTHS, start=1):
        month_schedule = [
            duty for duty in schedule
            if date.fromisoformat(duty["date"]).month == month_index
        ]
        parts.append(
            f"<section><h2>{month_name.capitalize()} 2027</h2>"
            "<table><thead><tr><th>Date</th><th>Occasion</th>"
            "<th>Equine</th><th>Canine</th><th>Rurale</th></tr></thead><tbody>"
        )
        for duty in month_schedule:
            duty_date = date.fromisoformat(duty["date"])
            date_label = f"{duty_date.day} {month_name}"
            holiday_name = FRENCH_PUBLIC_HOLIDAYS.get(duty["date"])
            occasion = (
                f"Dimanche — {holiday_name}"
                if holiday_name and duty_date.weekday() == 6
                else holiday_name or "Dimanche"
            )
            parts.append(
                f"<tr><th scope=\"row\">{date_label}</th>"
                f"<td>{escape(occasion)}</td>"
            )
            for speciality in SPECIALITIES:
                assigned = [
                    item for item in duty["assignments"]
                    if speciality in item["specialities"]
                ]
                if assigned:
                    badges = "".join(
                        f'<li><span class="badge c{person_indices.get(item["person"], 0)}">'
                        f'{escape(item["person"])}</span></li>'
                        for item in assigned
                    )
                    parts.append(f'<td><ul class="people">{badges}</ul></td>')
                else:
                    parts.append("<td>—</td>")
            parts.append("</tr>")
        parts.append("</tbody></table></section>")

    parts.append("</main></body></html>")
    return "".join(parts).encode("utf-8")


class ScheduleHandler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > 10000:
            raise ValueError("Corps de requête invalide")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("Un objet JSON est attendu")
        return data

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/export/public-schedule.html":
            people = load_people()
            ensure_people_data_current(people)
            with database() as connection:
                rows = connection.execute(
                    "SELECT duty_date, person, specialities FROM assignments ORDER BY duty_date, person"
                ).fetchall()
            schedule_by_date = {}
            for row in rows:
                schedule_by_date.setdefault(row["duty_date"], []).append({
                    "person": row["person"],
                    "specialities": json.loads(row["specialities"]),
                })
            schedule = [
                {"date": duty_date, "assignments": assignments}
                for duty_date, assignments in schedule_by_date.items()
            ]
            if not schedule:
                self.send_json(409, {"error": "Générez le planning avant de créer la version publique."})
                return
            body = render_public_schedule(people, schedule)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="planning-public-2027.html"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/state":
            people = load_people()
            ensure_people_data_current(people)
            with database() as connection:
                public_holiday_work = [dict(row) for row in connection.execute(
                    "SELECT id, person, holiday_date FROM public_holiday_work ORDER BY holiday_date, person"
                )]
                day_status_overrides = [dict(row) for row in connection.execute(
                    "SELECT person, day_date, status FROM day_status_overrides ORDER BY day_date, person"
                )]
                rows = connection.execute(
                    "SELECT duty_date, person, specialities FROM assignments ORDER BY duty_date, person"
                ).fetchall()
            schedule_by_date = {}
            for row in rows:
                schedule_by_date.setdefault(row["duty_date"], []).append({
                    "person": row["person"],
                    "specialities": json.loads(row["specialities"]),
                })
            schedule = [
                {"date": duty_date, "assignments": assignments}
                for duty_date, assignments in schedule_by_date.items()
            ]
            self.send_json(200, {
                "year": YEAR,
                "people": people,
                "public_holidays": [
                    {"date": holiday_date, "name": name}
                    for holiday_date, name in FRENCH_PUBLIC_HOLIDAYS.items()
                ],
                "public_holiday_work": public_holiday_work,
                "day_status_overrides": day_status_overrides,
                "schedule": schedule,
                "workday_totals": calculate_workday_totals(
                    people, schedule, public_holiday_work, day_status_overrides
                ),
            })
            return
        if path in ("/", "/schedule.html"):
            body = PAGE_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_json(404, {"error": "Page introuvable"})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/day-status":
                data = self.read_json()
                person_name = data.get("person")
                day_value = data.get("date")
                status = data.get("status")
                if (
                    not isinstance(person_name, str)
                    or not isinstance(day_value, str)
                    or status not in ("off", "worked")
                ):
                    raise ValueError("Choisissez une personne, une date et un état valide")
                selected_day = date.fromisoformat(day_value)
                if selected_day.year != YEAR:
                    raise ValueError("Les changements doivent concerner l’année 2027")
                people = load_people()
                person = next((item for item in people if item["name"] == person_name), None)
                if person is None:
                    raise ValueError("Choisissez une personne présente dans people.csv")

                cascaded_dates = []
                with database() as connection:
                    connection.execute(
                        """INSERT OR REPLACE INTO day_status_overrides (person, day_date, status)
                           VALUES (?, ?, ?)""",
                        (person_name, selected_day.isoformat(), status),
                    )
                    if selected_day.isoformat() in FRENCH_PUBLIC_HOLIDAYS:
                        if status == "worked":
                            connection.execute(
                                """INSERT OR IGNORE INTO public_holiday_work (person, holiday_date)
                                   VALUES (?, ?)""",
                                (person_name, selected_day.isoformat()),
                            )
                        else:
                            connection.execute(
                                "DELETE FROM public_holiday_work WHERE person = ? AND holiday_date = ?",
                                (person_name, selected_day.isoformat()),
                            )
                    if status == "off" and selected_day.weekday() < 5:
                        monday = selected_day - timedelta(days=selected_day.weekday())
                        weekday_dates = [
                            (monday + timedelta(days=offset)).isoformat()
                            for offset in range(5)
                        ]
                        placeholders = ", ".join("?" for _ in weekday_dates)
                        off_dates = {
                            row["day_date"]
                            for row in connection.execute(
                                f"""SELECT day_date FROM day_status_overrides
                                    WHERE person = ? AND status = 'off'
                                    AND day_date IN ({placeholders})""",
                                [person_name] + weekday_dates,
                            )
                        }
                        if all(day_value in off_dates for day_value in weekday_dates):
                            adjacent_weekend = [
                                monday - timedelta(days=2),
                                monday - timedelta(days=1),
                                monday + timedelta(days=5),
                                monday + timedelta(days=6),
                            ]
                            cascaded_dates = [
                                day.isoformat()
                                for day in adjacent_weekend
                                if day.year == YEAR
                            ]
                            connection.executemany(
                                """INSERT OR REPLACE INTO day_status_overrides
                                   (person, day_date, status) VALUES (?, ?, 'off')""",
                                [(person_name, day_value) for day_value in cascaded_dates],
                            )
                            connection.executemany(
                                """DELETE FROM public_holiday_work
                                   WHERE person = ? AND holiday_date = ?""",
                                [
                                    (person_name, day_value)
                                    for day_value in cascaded_dates
                                    if day_value in FRENCH_PUBLIC_HOLIDAYS
                                ],
                            )
                    connection.execute("DELETE FROM assignments")
                self.send_json(200, {
                    "person": person_name,
                    "date": selected_day.isoformat(),
                    "status": status,
                    "cascaded_dates": cascaded_dates,
                })
                return

            if path == "/api/public-holiday-work":
                data = self.read_json()
                person = data.get("person")
                holiday_date_value = data.get("date")
                if not isinstance(person, str) or not isinstance(holiday_date_value, str):
                    raise ValueError("Choisissez une personne et un jour férié")
                holiday_date = date.fromisoformat(holiday_date_value)
                if person not in {item["name"] for item in load_people()}:
                    raise ValueError("Choisissez une personne présente dans people.csv")
                if holiday_date.isoformat() not in FRENCH_PUBLIC_HOLIDAYS:
                    raise ValueError("Cette date n’est pas un jour férié national en 2027")
                with database() as connection:
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO public_holiday_work (person, holiday_date)
                           VALUES (?, ?)""",
                        (person, holiday_date.isoformat()),
                    )
                    if not cursor.rowcount:
                        raise ValueError("Ce jour férié est déjà marqué comme travaillé")
                    work_id = cursor.lastrowid
                    connection.execute(
                        """INSERT OR REPLACE INTO day_status_overrides (person, day_date, status)
                           VALUES (?, ?, 'worked')""",
                        (person, holiday_date.isoformat()),
                    )
                    connection.execute("DELETE FROM assignments")
                self.send_json(201, {
                    "id": work_id,
                    "person": person,
                    "holiday_date": holiday_date.isoformat(),
                })
                return

            if path == "/api/generate":
                people = load_people()
                ensure_people_data_current(people)
                with database() as connection:
                    day_status_overrides = [dict(row) for row in connection.execute(
                        "SELECT person, day_date, status FROM day_status_overrides"
                    )]
                try:
                    schedule = generate_schedule(people, day_status_overrides)
                except ValueError as error:
                    self.send_json(409, {"error": str(error)})
                    return
                with database() as connection:
                    connection.execute("DELETE FROM assignments")
                    connection.execute("DELETE FROM public_holiday_work")
                    connection.executemany(
                        """DELETE FROM day_status_overrides
                           WHERE day_date = ? AND status = 'worked'""",
                        [(holiday_date,) for holiday_date in FRENCH_PUBLIC_HOLIDAYS],
                    )
                    connection.executemany(
                        "INSERT INTO assignments (duty_date, person, specialities) VALUES (?, ?, ?)",
                        [
                            (item["date"], assignment["person"],
                             json.dumps(assignment["specialities"]))
                            for item in schedule
                            for assignment in item["assignments"]
                        ],
                    )
                self.send_json(200, {
                    "duties": len(schedule),
                    "sundays": sum(
                        date.fromisoformat(item["date"]).weekday() == 6
                        for item in schedule
                    ),
                    "public_holidays": len(FRENCH_PUBLIC_HOLIDAYS),
                })
                return
            self.send_json(404, {"error": "Page introuvable"})
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": str(error)})

    def do_DELETE(self):
        path = urlparse(self.path).path
        public_work_prefix = "/api/public-holiday-work/"
        if path.startswith(public_work_prefix):
            try:
                work_id = int(path[len(public_work_prefix):])
            except ValueError:
                self.send_json(400, {"error": "Identifiant de jour férié invalide"})
                return
            with database() as connection:
                work = connection.execute(
                    "SELECT person, holiday_date FROM public_holiday_work WHERE id = ?",
                    (work_id,),
                ).fetchone()
                cursor = connection.execute(
                    "DELETE FROM public_holiday_work WHERE id = ?", (work_id,)
                )
                if cursor.rowcount:
                    connection.execute(
                        """INSERT OR REPLACE INTO day_status_overrides (person, day_date, status)
                           VALUES (?, ?, 'off')""",
                        (work["person"], work["holiday_date"]),
                    )
                    connection.execute("DELETE FROM assignments")
            if cursor.rowcount:
                self.send_json(200, {"deleted": work_id})
            else:
                self.send_json(404, {"error": "Jour férié travaillé introuvable"})
            return

        self.send_json(404, {"error": "Page introuvable"})

    def log_message(self, format_string, *args):
        print("%s - %s" % (self.address_string(), format_string % args))


def main():
    global DATABASE
    parser = argparse.ArgumentParser(description="Run the shared 2027 Sunday duty scheduler")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (use 0.0.0.0 on a trusted LAN)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=DATABASE, help="SQLite database file")
    args = parser.parse_args()

    DATABASE = args.database
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    load_people()
    initialize_database()
    ensure_people_data_current(load_people())
    server = ThreadingHTTPServer((args.host, args.port), ScheduleHandler)
    print(f"Open http://localhost:{args.port}/ in a browser")
    if args.host == "0.0.0.0":
        print("Shared access is available to devices on the trusted network using this host's IP address.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
