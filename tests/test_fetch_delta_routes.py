import json
from datetime import date, datetime, timedelta, timezone

from backend.app.domain.models import FlightSegment
from scripts.demos.fetch_delta_routes import (
    build_route_list,
    summarize_routes,
    default_sample_date,
    load_observed,
)


def flight(number, origin, destination, carrier="DL", minutes=120):
    when = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    return FlightSegment(
        flight_number=number,
        operating_carrier=carrier,
        origin=origin,
        destination=destination,
        departure_time=when,
        arrival_time=when + timedelta(minutes=minutes),
    )


def test_summarize_routes_counts_distinct_delta_flights_and_median_minutes():
    flights = [
        flight("DL1", "JFK", "ATL", minutes=140),
        flight("DL1", "JFK", "ATL", minutes=140),  # duplicate page result
        flight("DL2", "JFK", "ATL", minutes=150),
        flight("DL4", "JFK", "ATL", minutes=170),
        flight("DL3", "JFK", "LAX", minutes=390),
        flight("AA9", "JFK", "LAX", carrier="AA"),
    ]

    assert summarize_routes(flights) == {
        ("JFK", "ATL"): {"daily_flights": 3, "block_minutes": 150},
        ("JFK", "LAX"): {"daily_flights": 1, "block_minutes": 390},
    }


def test_build_route_list_adds_assumed_returns_only_when_missing():
    observed = {
        "JFK": {
            ("JFK", "ATL"): {"daily_flights": 2, "block_minutes": 150},
            ("JFK", "AUS"): {"daily_flights": 1, "block_minutes": 245},
        },
        "ATL": {("ATL", "JFK"): {"daily_flights": 3, "block_minutes": 135}},
    }

    routes = {
        (r["origin"], r["destination"]): r
        for r in build_route_list(observed)
    }

    assert routes[("ATL", "JFK")]["daily_flights"] == 3
    assert routes[("ATL", "JFK")]["source"] == "observed"
    assert routes[("AUS", "JFK")] == {
        "origin": "AUS",
        "destination": "JFK",
        "daily_flights": 1,
        "block_minutes": 245,
        "source": "assumed_return",
    }


def test_load_observed_ignores_assumed_returns(tmp_path):
    path = tmp_path / "routes.json"
    stats = {"daily_flights": 1, "block_minutes": 245}
    path.write_text(json.dumps({"routes": build_route_list({
        "JFK": {("JFK", "AUS"): stats},
    })}))

    assert load_observed(path) == {"JFK": {("JFK", "AUS"): stats}}


def test_default_sample_date_is_a_wednesday_about_three_weeks_out():
    sample = default_sample_date(date(2026, 10, 1))

    assert sample == date(2026, 10, 28)


def test_default_sample_date_skips_the_holiday_schedule():
    assert default_sample_date(date(2026, 11, 28)) == date(2027, 1, 13)
    assert default_sample_date(date(2026, 12, 20)) == date(2027, 1, 13)
