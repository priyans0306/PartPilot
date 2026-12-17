import json
from functools import lru_cache
from pathlib import Path


_LOCATION_DATA_PATH = Path(__file__).resolve().parents[1] / "data" / "india_locations.json"


@lru_cache(maxsize=1)
def _load_locations() -> dict[str, tuple[str, ...]]:
    with _LOCATION_DATA_PATH.open(encoding="utf-8") as location_file:
        raw_locations = json.load(location_file)
    if not isinstance(raw_locations, dict):
        raise ValueError("India location data must be a mapping of states to cities.")

    locations: dict[str, tuple[str, ...]] = {}
    for state, cities in raw_locations.items():
        if not isinstance(state, str) or not isinstance(cities, list):
            raise ValueError("India location data contains an invalid state or city list.")
        clean_cities = tuple(
            sorted({city.strip() for city in cities if isinstance(city, str) and city.strip()})
        )
        if not clean_cities:
            raise ValueError(f"India location data has no cities for {state}.")
        locations[state] = clean_cities
    return locations


def get_india_states() -> tuple[str, ...]:
    return tuple(sorted(_load_locations()))


def get_india_cities(state: str) -> tuple[str, ...]:
    return _load_locations().get(state, ())
