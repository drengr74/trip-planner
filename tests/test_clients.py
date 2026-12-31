import io
import json
from unittest.mock import Mock, patch

from support import DEST, SETTINGS, TRIP, OfflineCase, crew_output, place, research
from trip_planner import geocode, maps_tools, places_osm, routes_osrm as osrm, service


def response(payload):
    return io.BytesIO(json.dumps(payload).encode())


class ClientTests(OfflineCase):
    def test_nominatim(self):
        base = dict(name="Krabi", display_name="Krabi", lat="8", lon="98", osm_type="node")
        rows = [dict(base, addresstype="province", osm_id=1), dict(base, addresstype="city", osm_id=2)]
        with patch.object(geocode, "urlopen", return_value=response(rows)):
            region, town = geocode.search_destination_candidates("Krabi", SETTINGS)
        with self.assertRaises(geocode.GeocodeError):
            geocode.candidate_to_geocode_result(region)
        self.assertEqual(geocode.candidate_to_geocode_result(town).osm_id, 2)

    def test_overpass(self):
        row = dict(type="node", id=1, lat=8, lon=98, tags={"name": "Gym", "sport": "jiu-jitsu"})
        with patch.object(places_osm, "urlopen", return_value=response({"elements": [row]})):
            found = places_osm.search_places(8, 98, settings=SETTINGS, interests=("БЖЖ",))
        self.assertEqual([p.name for p in found], ["Gym"])

    def test_osrm(self):
        for row, minutes, km in [({"duration": 600, "distance": 21000}, True, True),
                                 ({"duration": 600}, True, False), ({"distance": 21000}, False, True)]:
            with self.subTest(row=row), patch.object(osrm, "urlopen", return_value=response(
                    {"code": "Ok", "routes": [row]})) as send:
                route = osrm.travel_time(7, 98, 8, 99, settings=SETTINGS)
                url = send.call_args.args[0].full_url
                self.assertIn("98,7;99,8", url)
                self.assertNotIn("steps=", url)
                text = osrm.format_osrm_measures(route.duration_seconds, route.distance_meters)
                self.assertEqual("10 мин" in text, minutes)
                self.assertEqual("21.0 км" in text, km)

    def test_no_route(self):
        for payload in ({"code": "NoRoute"}, {"code": "Ok", "routes": [{}]}):
            with patch.object(osrm, "urlopen", return_value=response(payload)):
                with self.assertRaises(osrm.RoutesError):
                    osrm.travel_time(7, 98, 8, 99, settings=SETTINGS)

    def test_intercity(self):
        with patch.object(osrm, "load_osm_settings", return_value=SETTINGS), patch.object(
                osrm, "urlopen", side_effect=TimeoutError()) as send:
            self.assertIn(maps_tools.INTERCITY_TIME_UNVERIFIED, maps_tools.format_intercity_driving("A", "B"))
            send.assert_not_called()
            text = maps_tools.format_intercity_driving("A", "B", origin_latitude=7, origin_longitude=98,
                                                       destination_latitude=8, destination_longitude=99)
            self.assertIn("steps=true", send.call_args.args[0].full_url)
            self.assertIn(maps_tools.INTERCITY_TIME_UNVERIFIED, text)

    def test_crew(self):
        crew = Mock()
        crew.kickoff.return_value = crew_output("День 1\n- Museum node/1\nДень 2\n- Extra way/999")
        with patch.object(service, "create_crew_with_state", return_value=(crew, research([place()]))):
            result = service.plan_trip_with_view(TRIP, DEST)
        crew.kickoff.assert_called_once_with()
        self.assertIn("way/999", " ".join(result.view.remarks))
        self.assertEqual(result.raw, result.crew.raw)

    def test_diving_query(self):
        row = dict(type="node", id=2, lat=8, lon=98, tags={"name": "Club", "sport": "scuba_diving"})
        with patch.object(places_osm, "_wait_for_rate_limit"), patch.object(
                places_osm, "urlopen", return_value=response({"elements": [row]})) as send:
            found = places_osm.search_places(8, 98, settings=SETTINGS, interests=("Scuba Diving",))
            self.assertIn(b"scuba_diving", send.call_args.args[0].data)
        self.assertTrue(maps_tools.osm_place_confirms_interest(found[0], "дайвинг"))
        self.assertNotIn("scuba_diving", places_osm._build_query(8, 98, 30000))

    def test_partial_overpass(self):
        with self.assertRaises(places_osm.PlacesError):
            places_osm._parse_overpass_elements('{"remark":"Query timed out","elements":[]}')
