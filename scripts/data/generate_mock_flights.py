"""Generate mock flights for the Jan 15-17, 2027 demo weekend.

Routes, daily flight counts, and durations come from Delta's real schedule
(backend/data/delta_routes.json, built by scripts.demos.fetch_delta_routes).
Flight numbers and departure times are FICTIONAL. Output is deterministic
(fixed seed) so eval answers stay stable. The original November 2026 demo
flights are kept unchanged.

    python -m scripts.data.generate_mock_flights
"""

import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from backend.app.airports.timezones import get_airport_timezone


DATA_DIR = Path(__file__).resolve().parents[2] / "backend" / "data"
ROUTES_PATH = DATA_DIR / "delta_routes.json"
OUTPUT_PATH = DATA_DIR / "mock_flights.json"
LEGACY_PREFIX = "2026-11-"

# Friday full schedule, Saturday half, Sunday full (returns).
DEMO_DAYS = {date(2027, 1, 15): 1.0, date(2027, 1, 16): 0.5, date(2027, 1, 17): 1.0}

# Candidate local departure times, every 15 minutes from 6:00 to 21:45.
DEPARTURE_SLOTS = [time(hour, minute) for hour in range(6, 22) for minute in (0, 15, 30, 45)]


def make_flight(number: int, route: dict, day: date, departure_local: time) -> dict:
    departure = datetime.combine(day, departure_local, tzinfo=get_airport_timezone(route["origin"]))
    arrival = departure + timedelta(minutes=route["block_minutes"])

    return {
        "flight_number": f"DL{number}",
        "operating_carrier": "DL",
        "origin": route["origin"],
        "destination": route["destination"],
        "departure_time": departure.isoformat(),
        "arrival_time": arrival.astimezone(get_airport_timezone(route["destination"])).isoformat(),
    }


def generate_flights(routes: list[dict], seed: int = 2027) -> list[dict]:
    rng = random.Random(seed)
    flights = []
    number = 1000

    for route in routes:
        for day, share in DEMO_DAYS.items():
            count = min(len(DEPARTURE_SLOTS), max(1, round(route["daily_flights"] * share)))
            for slot in sorted(rng.sample(DEPARTURE_SLOTS, count)):
                flights.append(make_flight(number, route, day, slot))
                number += 1

    return flights


def main() -> None:
    if not ROUTES_PATH.exists():
        raise SystemExit(
            f"{ROUTES_PATH} not found. Run: python -m scripts.demos.fetch_delta_routes"
        )

    routes = json.loads(ROUTES_PATH.read_text(encoding="utf-8"))["routes"]
    legacy = [
        flight
        for flight in json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        if flight["departure_time"].startswith(LEGACY_PREFIX)
    ]
    flights = legacy + generate_flights(routes)

    OUTPUT_PATH.write_text(json.dumps(flights, indent=4) + "\n", encoding="utf-8")
    print(f"Wrote {len(flights)} flights from {len(routes)} routes to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
