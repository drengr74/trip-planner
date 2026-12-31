from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from trip_planner import maps_tools, service
from trip_planner.config import OsmSettings
from trip_planner.geocode import GeocodeResult
from trip_planner.places_osm import Place
from trip_planner.trip import BudgetMode, TripRequest
from trip_planner.web_search import WebSearchOutcome

DEST = GeocodeResult("Krabi", "Krabi, Thailand", 8.06, 98.92, place_kind="city", region="Krabi")
TRIP = TripRequest("Phuket", "Krabi", 2, Decimal("500"), "THB", BudgetMode.PER_DAY,
                   ("food",), ("музей",), "автомобиль")
SETTINGS = OsmSettings("Test", "https://geo.invalid", "https://places.invalid",
                       "https://routes.invalid", 30000)


def place(i=1, category="tourism=museum", name="Museum", tags=()):
    return Place("node", i, name, 8.0, 98.0, float(i), category, tags)


def crew_output(itinerary, review="Замечаний нет.", research=""):
    return SimpleNamespace(tasks_output=[SimpleNamespace(raw=x)
                                         for x in (research, itinerary, review)], raw="")


def render(state, itinerary, review="Замечаний нет.", research="", trip=TRIP):
    result = crew_output(itinerary, review, research)
    view = service._attach_saved_blocks(result, state, trip)
    return view, result.raw


def research(places, interests=TRIP.interests, state=None):
    if state is None:
        state = {"cache": {}, "blocked": False}
    error = isinstance(places, Exception)
    with patch.object(maps_tools, "search_places", side_effect=places if error else None,
                      return_value=places), patch.object(maps_tools, "tool", lambda _: lambda fn: fn):
        maps_tools.build_researcher_tools(DEST, interests, state)[0]()
    return state


class OfflineCase(TestCase):
    def setUp(self):
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("network forbidden")))
        self.search = self.enterContext(patch.object(
            maps_tools, "search_web", return_value=WebSearchOutcome(unavailable=True)))
