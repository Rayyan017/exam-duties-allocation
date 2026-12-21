# Exam Duties Allocation System

![CI](https://github.com/Rayyan017/exam-duties-allocation/actions/workflows/ci.yml/badge.svg)

A Django web application that assigns teachers and staff to examination invigilation
duties for an existing exam timetable. Bahria University, Karachi Campus: Software
Construction (SEN-311), Fall 2026.

**Group members:** (name and ID for each member)

## What it does

- The **examination coordinator** manages staff, availability, duty limits, rooms and
  examinations, generates allocations, replaces staff with validated checks, publishes
  rosters, and prints or exports them.
- **Staff members** log in to see their own published duties and receive live
  notifications when their duties are revised.
- Published rosters are immutable snapshots. Changing one creates a new version, and every
  change is recorded in an audit log.

The system assigns invigilators to an existing timetable. It does not create timetables.

## Requirements

- Python 3.12 or newer, and Git, **or** Docker Desktop

## Run locally

```
git clone https://github.com/Rayyan017/exam-duties-allocation.git
cd exam-duties-allocation
python -m venv venv
venv\Scripts\activate          # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000/ and log in. The superuser is the coordinator.

## Run with Docker

```
docker compose up --build -d
docker compose exec web python manage.py createsuperuser
```

Open http://localhost:8000/. The database is kept in the `exam_data` volume, so it
survives `docker compose down`. Use `docker compose down -v` to delete it.

Note: with `DEBUG=False` the Django admin pages are unstyled, because static files are not
served. The application's own pages are not affected.

## Demo data

```
python manage.py seed_demo_data --reset --generate
```

Loads 5 staff, 3 rooms and 3 examinations and generates a draft roster. It deletes the
existing staff, rooms, exams and rosters. Demo staff log in as `demo_ali`, `demo_bilal`,
`demo_hina`, `demo_sana` or `demo_zara` with the password `Demo-pass-12345`.

`--size perf` loads 100 staff, 20 sessions and 50 room requirements for performance testing.

## Tests

```
python manage.py test
```

Coverage (optional): `pip install -r requirements-dev.txt`, then
`coverage run manage.py test` and `coverage report`.

Continuous integration runs the checks, the tests and a Docker build on every push and
pull request (`.github/workflows/ci.yml`).

## Project layout

| Folder | Purpose |
|---|---|
| `accounts` | Login, roles and dashboards |
| `staff` | Staff records and availability |
| `exams` | Rooms, examination sessions and required invigilators |
| `allocation` | Rules, the greedy allocation engine, rosters, versions, audit log, export |
| `notifications` | WebSocket notifications (Django Channels) |

## Known limitations

- Examinations cannot cross midnight.
- The in-memory channel layer works in one server process only. A multi-process
  deployment would need Redis.
- Greedy allocation has no look-ahead, so it can leave a vacancy that a smarter search
  could fill.