import argparse
import csv
from html import escape
import itertools
import json
import sqlite3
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
SPECIALITIES = ("equine", "canine", "rural")
SPECIALITY_LABELS = {"equine": "Équin", "canine": "Canin", "rural": "Rural"}
FRENCH_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)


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
        if rows.fieldnames != ["name", "specialities"]:
            raise ValueError("people.csv must have name,specialities columns")
        people = []
        names = set()
        for row in rows:
            name = row["name"].strip()
            specialities = [item.strip() for item in row["specialities"].split(";") if item.strip()]
            if not name or name in names or not specialities:
                raise ValueError("Each CSV row needs a unique name and at least one speciality")
            if any(item not in SPECIALITIES for item in specialities):
                raise ValueError(f"Unknown speciality for {name}")
            names.add(name)
            people.append({"name": name, "specialities": specialities})
    if not people:
        raise ValueError("people.csv contains no people")
    return people


def initialize_database():
    with database() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS holidays (
                id INTEGER PRIMARY KEY,
                person TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS assignments (
                weekend TEXT NOT NULL,
                person TEXT NOT NULL,
                specialities TEXT NOT NULL,
                PRIMARY KEY (weekend, person)
            )"""
        )


def year_weekends():
    current = date(YEAR, 1, 1)
    while current.weekday() != 5:
        current += timedelta(days=1)
    while current.year == YEAR:
        yield current
        current += timedelta(days=7)


def generate_schedule(people, holiday_rows):
    people_by_name = {person["name"]: person for person in people}
    unavailable = {name: [] for name in people_by_name}
    for holiday in holiday_rows:
        if holiday["person"] in unavailable:
            unavailable[holiday["person"]].append(
                (date.fromisoformat(holiday["start_date"]), date.fromisoformat(holiday["end_date"]))
            )

    weekend_options = []
    uncovered = []
    for saturday in year_weekends():
        sunday = saturday + timedelta(days=1)
        available = [
            person for person in people
            if not any(start <= sunday and end >= saturday
                       for start, end in unavailable[person["name"]])
        ]
        teams = []
        for size in range(1, len(available) + 1):
            teams = [
                team for team in itertools.combinations(available, size)
                if all(any(speciality in member["specialities"] for member in team)
                       for speciality in SPECIALITIES)
            ]
            if teams:
                break
        if not teams:
            uncovered.append(saturday.isoformat())
        else:
            weekend_options.append((saturday, teams))

    if uncovered:
        raise ValueError("Aucune équipe disponible ne peut assurer les week-ends suivants : " + ", ".join(uncovered))

    counts = {person["name"]: 0 for person in people}
    schedule = []
    for saturday, teams in sorted(weekend_options, key=lambda item: (len(item[1]), item[0])):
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
            "weekend": saturday.isoformat(),
            "assignments": [
                {"person": member["name"], "specialities": member["specialities"]}
                for member in chosen
            ],
        })
    return sorted(schedule, key=lambda item: item["weekend"])


def calculate_workday_totals(people, holiday_rows, schedule):
    holiday_ranges = {person["name"]: [] for person in people}
    for holiday in holiday_rows:
        if holiday["person"] in holiday_ranges:
            holiday_ranges[holiday["person"]].append(
                (date.fromisoformat(holiday["start_date"]), date.fromisoformat(holiday["end_date"]))
            )

    weekend_counts = {person["name"]: 0 for person in people}
    for weekend in schedule:
        for assignment in weekend["assignments"]:
            if assignment["person"] in weekend_counts:
                weekend_counts[assignment["person"]] += 1

    schedule_generated = bool(schedule)
    totals = []
    for person in people:
        weekday_days = 0
        current = date(YEAR, 1, 1)
        last_day = date(YEAR, 12, 31)
        while current <= last_day:
            is_holiday = any(start <= current <= end for start, end in holiday_ranges[person["name"]])
            if current.weekday() < 5 and not is_holiday:
                weekday_days += 1
            current += timedelta(days=1)

        assigned_weekends = weekend_counts[person["name"]] if schedule_generated else None
        weekend_days = assigned_weekends * 2 if assigned_weekends is not None else None
        totals.append({
            "person": person["name"],
            "weekday_days": weekday_days,
            "assigned_weekends": assigned_weekends,
            "total_days": weekday_days + weekend_days if weekend_days is not None else None,
        })
    return totals


def render_public_schedule(people, schedule):
    person_indices = {person["name"]: index % 8 for index, person in enumerate(people)}
    assigned_names = {
        assignment["person"]
        for weekend in schedule
        for assignment in weekend["assignments"]
    }

    parts = [
        '<!doctype html><html lang="fr"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>Planning public des week-ends 2027</title>',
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
        "<header><h1>Planning public des week-ends 2027</h1>",
        "<p>Version en lecture seule contenant uniquement les affectations des week-ends.</p></header>",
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
            weekend for weekend in schedule
            if date.fromisoformat(weekend["weekend"]).month == month_index
        ]
        parts.append(
            f"<section><h2>{month_name.capitalize()} 2027</h2>"
            "<table><thead><tr><th>Week-end</th>"
            "<th>Équin</th><th>Canin</th><th>Rural</th></tr></thead><tbody>"
        )
        for weekend in month_schedule:
            saturday = date.fromisoformat(weekend["weekend"])
            date_label = f"{saturday.day} {month_name}"
            parts.append(f"<tr><th scope=\"row\">{date_label}</th>")
            for speciality in SPECIALITIES:
                assigned = [
                    item for item in weekend["assignments"]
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
            with database() as connection:
                rows = connection.execute(
                    "SELECT weekend, person, specialities FROM assignments ORDER BY weekend, person"
                ).fetchall()
            schedule_by_date = {}
            for row in rows:
                schedule_by_date.setdefault(row["weekend"], []).append({
                    "person": row["person"],
                    "specialities": json.loads(row["specialities"]),
                })
            schedule = [
                {"weekend": weekend, "assignments": assignments}
                for weekend, assignments in schedule_by_date.items()
            ]
            if not schedule:
                self.send_json(409, {"error": "Générez le planning avant de créer la version publique."})
                return
            body = render_public_schedule(people, schedule)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="planning-public-week-ends-2027.html"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/state":
            people = load_people()
            with database() as connection:
                holidays = [dict(row) for row in connection.execute(
                    "SELECT id, person, start_date, end_date FROM holidays ORDER BY start_date, person"
                )]
                rows = connection.execute(
                    "SELECT weekend, person, specialities FROM assignments ORDER BY weekend, person"
                ).fetchall()
            schedule_by_date = {}
            for row in rows:
                schedule_by_date.setdefault(row["weekend"], []).append({
                    "person": row["person"],
                    "specialities": json.loads(row["specialities"]),
                })
            schedule = [
                {"weekend": weekend, "assignments": assignments}
                for weekend, assignments in schedule_by_date.items()
            ]
            self.send_json(200, {
                "year": YEAR,
                "people": people,
                "holidays": holidays,
                "schedule": schedule,
                "workday_totals": calculate_workday_totals(people, holidays, schedule),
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
            if path == "/api/holidays":
                data = self.read_json()
                person = data.get("person")
                start_value = data.get("start")
                if not isinstance(person, str) or not isinstance(start_value, str):
                    raise ValueError("Choisissez une personne et une date de début de congé")
                start = date.fromisoformat(start_value)
                people = load_people()
                names = {item["name"] for item in people}
                if person not in names:
                    raise ValueError("Choisissez une personne présente dans people.csv")
                if start.weekday() == 5:
                    end = start + timedelta(days=8)
                    if start.year != YEAR:
                        raise ValueError("Un premier congé doit commencer un samedi en 2027")
                elif start.weekday() == 0:
                    end = start + timedelta(days=6)
                else:
                    raise ValueError("Un premier congé commence un samedi; une semaine consécutive commence un lundi")
                if start > date(YEAR, 12, 31) or end < date(YEAR, 1, 1):
                    raise ValueError("Le congé doit chevaucher l’année 2027")
                with database() as connection:
                    existing = connection.execute(
                        "SELECT start_date, end_date FROM holidays WHERE person = ?", (person,)
                    ).fetchall()
                    if any(start.isoformat() == row["start_date"] for row in existing):
                        raise ValueError("Un congé existe déjà pour cette semaine")
                    if any(
                        start.isoformat() <= row["end_date"] and end.isoformat() >= row["start_date"]
                        for row in existing
                    ):
                        raise ValueError("Le congé chevauche un congé déjà enregistré")
                    if start.weekday() == 0 and not any(
                        (start - timedelta(days=1)).isoformat() == row["end_date"] for row in existing
                    ):
                        raise ValueError("Une semaine commençant le lundi doit suivre immédiatement un congé existant")
                    cursor = connection.execute(
                        "INSERT INTO holidays (person, start_date, end_date) VALUES (?, ?, ?)",
                        (person, start.isoformat(), end.isoformat()),
                    )
                    holiday_id = cursor.lastrowid
                    connection.execute("DELETE FROM assignments")
                self.send_json(201, {
                    "id": holiday_id,
                    "person": person,
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                })
                return

            if path == "/api/generate":
                with database() as connection:
                    holidays = [dict(row) for row in connection.execute(
                        "SELECT person, start_date, end_date FROM holidays"
                    )]
                try:
                    schedule = generate_schedule(load_people(), holidays)
                except ValueError as error:
                    self.send_json(409, {"error": str(error)})
                    return
                with database() as connection:
                    connection.execute("DELETE FROM assignments")
                    connection.executemany(
                        "INSERT INTO assignments (weekend, person, specialities) VALUES (?, ?, ?)",
                        [
                            (item["weekend"], assignment["person"],
                             json.dumps(assignment["specialities"]))
                            for item in schedule
                            for assignment in item["assignments"]
                        ],
                    )
                self.send_json(200, {"weekends": len(schedule)})
                return
            self.send_json(404, {"error": "Page introuvable"})
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json(400, {"error": str(error)})

    def do_DELETE(self):
        path = urlparse(self.path).path
        prefix = "/api/holidays/"
        if not path.startswith(prefix):
            self.send_json(404, {"error": "Page introuvable"})
            return
        try:
            holiday_id = int(path[len(prefix):])
        except ValueError:
            self.send_json(400, {"error": "Identifiant de congé invalide"})
            return
        with database() as connection:
            cursor = connection.execute("DELETE FROM holidays WHERE id = ?", (holiday_id,))
            if cursor.rowcount:
                connection.execute("DELETE FROM assignments")
        if cursor.rowcount:
            self.send_json(200, {"deleted": holiday_id})
        else:
            self.send_json(404, {"error": "Congé introuvable"})

    def log_message(self, format_string, *args):
        print("%s - %s" % (self.address_string(), format_string % args))


def main():
    global DATABASE
    parser = argparse.ArgumentParser(description="Run the shared 2027 weekend scheduler")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (use 0.0.0.0 on a trusted LAN)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=DATABASE, help="SQLite database file")
    args = parser.parse_args()

    DATABASE = args.database
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    load_people()
    initialize_database()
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
