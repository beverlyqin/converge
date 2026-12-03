"""Generate the demo mock flight schedule for the January 2027 demo weekend.

The original November 2026 demo flights are kept exactly as they are, so the
README demo scenario (JFK + SEA -> AUS) still works. This script replaces only
the generated January flights, so it is safe to re-run.

The output is deterministic: the same script always produces the same flights,
which keeps eval results comparable across runs.

Run:
    python -m scripts.data.generate_mock_flights
"""

import json
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path

from backend.app.airports.timezones import get_airport_timezone


OUTPUT_PATH = (
    Path(__file__).resolve().parents[2]
    / "backend"
    / "data"
    / "mock_flights.json"
)

LEGACY_PREFIX = "2026-11-"

# Demo weekend: Friday Jan 15 (outbound) to Sunday Jan 17, 2027 (return).
# Saturday morning flights give late travelers and replanning some options.
OUTBOUND_DAYS = [date(2027, 1, 15), date(2027, 1, 16)]
RETURN_DAYS = [date(2027, 1, 17)]

# Approximate block times in minutes. Each route is generated in both directions.
BLOCK_MINUTES = {
    # Traveler origins to meetup destinations
    ("JFK", "ATL"): 150, ("JFK", "AUS"): 245, ("JFK", "DEN"): 270,
    ("JFK", "MIA"): 190, ("JFK", "LAX"): 370, ("JFK", "SLC"): 300,
    ("JFK", "MSY"): 200, ("JFK", "SAN"): 375, ("JFK", "MSP"): 190,
    ("JFK", "DTW"): 120, ("JFK", "SEA"): 380,
    ("SEA", "ATL"): 290, ("SEA", "AUS"): 260, ("SEA", "DEN"): 160,
    ("SEA", "MIA"): 345, ("SEA", "LAX"): 165, ("SEA", "SLC"): 115,
    ("SEA", "MSY"): 275, ("SEA", "SAN"): 170, ("SEA", "MSP"): 205,
    ("SEA", "DTW"): 255,
    ("BOS", "ATL"): 165, ("BOS", "LAX"): 380, ("BOS", "DEN"): 280,
    ("BOS", "MIA"): 200, ("BOS", "SLC"): 310, ("BOS", "MSP"): 200,
    ("BOS", "DTW"): 125, ("BOS", "AUS"): 260,
    ("LAX", "ATL"): 280, ("LAX", "AUS"): 190, ("LAX", "DEN"): 150,
    ("LAX", "MIA"): 300, ("LAX", "SLC"): 110, ("LAX", "MSY"): 215,
    ("LAX", "MSP"): 215, ("LAX", "DTW"): 260,
    # Hub connections, so one-stop itineraries exist
    ("ATL", "AUS"): 150, ("ATL", "MIA"): 120, ("ATL", "DEN"): 200,
    ("ATL", "MSY"): 85, ("ATL", "SAN"): 290, ("ATL", "SLC"): 250,
    ("SLC", "AUS"): 170, ("SLC", "DEN"): 85, ("SLC", "SAN"): 120,
    ("SLC", "MSY"): 210, ("SLC", "MIA"): 280,
    ("MSP", "DEN"): 120, ("MSP", "AUS"): 170, ("MSP", "MIA"): 210,
    ("DTW", "MIA"): 185, ("DTW", "AUS"): 210, ("DTW", "DEN"): 205,
}

# Hubs get more departures per day than spoke routes.
HUBS = {"ATL", "SLC", "MSP", "DTW", "JFK", "LAX", "SEA"}

# Candidate local departure times, in 15-minute steps from 6:00 to 21:45.
DEPARTURE_SLOTS = [
    time(hour, minute)
    for hour in range(6, 22)
    for minute in (0, 15, 30, 45)
]


def departures_per_day(origin: str, destination: str) -> int:
    hub_count = (origin in HUBS) + (destination in HUBS)
    return {0: 2, 1: 3, 2: 4}[hub_count]


def make_flight(
    flight_number: int,
    origin: str,
    destination: str,
    day: date,
    departure_local: time,
    block_minutes: int,
) -> dict:
    departure = datetime.combine(
        day,
        departure_local,
        tzinfo=get_airport_timezone(origin),
    )
    arrival = (departure + timedelta(minutes=block_minutes)).astimezone(
        get_airport_timezone(destination)
    )

    return {
        "flight_number": f"DL{flight_number}",
        "operating_carrier": "DL",
        "origin": origin,
        "destination": destination,
        "departure_time": departure.isoformat(),
        "arrival_time": arrival.isoformat(),
    }


def generate_flights(seed: int = 2027) -> list[dict]:
    rng = random.Random(seed)
    flights = []
    flight_number = 1000

    for (a, b), minutes in sorted(BLOCK_MINUTES.items()):
        for origin, destination in ((a, b), (b, a)):
            for day in OUTBOUND_DAYS + RETURN_DAYS:
                count = departures_per_day(origin, destination)

                # Saturday has a lighter schedule.
                if day.weekday() == 5:
                    count = max(1, count - 2)

                slots = sorted(rng.sample(DEPARTURE_SLOTS, count))

                for slot in slots:
                    flights.append(
                        make_flight(
                            flight_number,
                            origin,
                            destination,
                            day,
                            slot,
                            minutes,
                        )
                    )
                    flight_number += 1

    return flights


def load_legacy_flights(path: Path) -> list[dict]:
    """Keep the original November demo flights unchanged."""

    if not path.exists():
        return []

    existing = json.loads(path.read_text(encoding="utf-8"))

    return [
        flight
        for flight in existing
        if flight["departure_time"].startswith(LEGACY_PREFIX)
    ]


def main() -> None:
    flights = load_legacy_flights(OUTPUT_PATH) + generate_flights()

    OUTPUT_PATH.write_text(
        json.dumps(flights, indent=4) + "\n",
        encoding="utf-8",
    )

    print(f"Wrote {len(flights)} flights to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
