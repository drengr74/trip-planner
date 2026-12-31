import io
import json
from urllib.error import HTTPError
from unittest.mock import patch

from support import OfflineCase, place, render, research
from trip_planner import maps_tools as maps, web_search as web
from trip_planner.places_osm import PlacesError, jiu_jitsu_interests

URL = "https://example.org/guide"


def outcome(url):
    return web.WebSearchOutcome(False, (web.WebSource("Guide", "example.org", url, "2026-01-01", "guide"),))


class SearchTests(OfflineCase):
    def test_shared_url(self):
        self.search.return_value = outcome(URL)
        state = research([], ("BJJ", "дайвинг"))
        answer = f"Оставить URL по интересу «BJJ»: {URL}\nОставить URL по интересу «дайвинг»:"
        view, _ = render(state, "", research=answer)
        self.assertEqual(view.interests[0].web[0].url, URL)
        self.assertFalse(view.interests[1].web)

    def test_empty_first_choice(self):
        self.search.side_effect = [outcome(URL + "/gym"), outcome(URL)]
        state = research([], ("BJJ", "дайвинг"))
        answer = f"Оставить URL по интересу «BJJ»:\nОставить URL по интересу «дайвинг»: {URL}"
        view, _ = render(state, "", research=answer)
        self.assertEqual([s.url for s in view.interests[1].web], [URL])
        self.assertFalse(view.interests[0].web)

    def test_rejected_url_next_to_id(self):
        state = research([place()], ("BJJ",))
        view, _ = render(state, f"День 1\n- Museum node/1 [site]({URL})")
        self.assertIn("Museum node/1", view.itinerary)
        self.assertNotIn(URL, view.itinerary)

    def test_search_once(self):
        self.search.return_value = outcome(URL)
        state = research([place()], ("музей", "BJJ", " bjj "))
        research([place()], ("музей", "BJJ"), state)
        self.search.assert_called_once_with("BJJ Krabi Krabi", max_results=10)

    def test_overpass_failed(self):
        state = research(PlacesError("timeout"))
        view, raw = render(state, "")
        self.assertIn("Overpass", raw)
        self.assertEqual([i.interest for i in view.interests], ["музей"])
        self.assertFalse(view.interests[0].confirmed)

    def test_empty_overpass(self):
        self.search.return_value = web.WebSearchOutcome(False)
        view, _ = render(research([]), "")
        self.assertEqual(view.interests[0].web_message, web.WEB_EMPTY)

    def test_place_41(self):
        places = [place(i, "natural=beach", "Beach") for i in range(1, 41)] + [place(41)]
        view, _ = render(research(places), "День 1\n- Museum node/41")
        self.assertEqual([p.osm_id for p in view.route_places], ["node/41"])
        self.assertIn(view.route_places[0], view.all_places)
        self.assertEqual(view.route_places[0].distance_m, 41)

    def test_bjj(self):
        for interest in ("БЖЖ", "BJJ", "бразильское джиу-джитсу", "Brazilian Jiu-Jitsu"):
            with self.subTest(interest=interest):
                self.assertTrue(jiu_jitsu_interests((interest,)))
                self.assertTrue(maps.osm_place_confirms_interest(
                    place(1, "sport=jiu-jitsu", "Club", (("sport", "jiu-jitsu"),)), interest))
                self.assertFalse(maps.osm_place_confirms_interest(
                    place(1, "sport=martial_arts", "Gym", (("sport", "martial_arts"),)), interest))

    def test_aliases(self):
        for interest, cat, name in [("музеи", "tourism=museum", "Gallery"),
                                    ("museum", "tourism=museum", "Gallery"),
                                    ("пляжи", "natural=beach", "Kata"),
                                    ("beach", "natural=beach", "Kata"),
                                    ("дайвинг", "tourism=attraction", "Scuba Diving Center")]:
            with self.subTest(interest=interest):
                self.assertTrue(maps.osm_place_confirms_interest(place(1, cat, name), interest))
                self.assertFalse(maps.osm_place_confirms_interest(place(2, "tourism=zoo", "Zoo"), interest))

    def test_without_key(self):
        with patch.object(web, "load_tavily_api_key", return_value=""), patch.object(web, "urlopen") as send:
            self.assertTrue(web.search_web("BJJ").unavailable)
            send.assert_not_called()

    @patch.object(web, "load_tavily_api_key", return_value="FAKE_TOKEN")
    def test_tavily_errors(self, key):
        for error in (HTTPError(URL, 429, "FAKE_TOKEN", {}, None), TimeoutError()):
            with patch.object(web, "urlopen", side_effect=error) as send:
                result = web.search_web("BJJ")
                self.assertTrue(result.unavailable)
                self.assertNotIn("FAKE_TOKEN", repr(result))
                self.assertEqual(send.call_count, 1)

    @patch.object(web, "load_tavily_api_key", return_value="FAKE_TOKEN")
    def test_bad_url(self, key):
        payload = {"results": [{"url": "https://[bad"}, {"url": URL}]}
        with patch.object(web, "urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            self.assertEqual([s.url for s in web.search_web("BJJ").sources], [URL])

    def test_links_only_in_research(self):
        self.search.return_value = outcome(URL)
        state = research([], ("BJJ",))
        answer = f"Оставить URL по интересу «BJJ»: {URL}"
        view, raw = render(state, f"День 1\n- [Club]({URL})\n- {URL}", research=answer)
        self.assertNotIn(URL, view.itinerary)
        self.assertNotIn("Club", view.itinerary)
        self.assertEqual(raw.count(URL), 1)

    def test_overpass_recovery(self):
        state = research(PlacesError("internal details"))
        self.search.assert_not_called()
        self.assertNotIn("internal details", repr(state))
        research([place()], state=state)
        self.assertNotIn("osm_error", state)
        self.assertTrue(render(state, "")[0].interests[0].confirmed)

    def test_bjj_name_boundary(self):
        self.assertTrue(maps.osm_place_confirms_interest(place(1, "sport=martial_arts", "БЖЖ Клуб"), "BJJ"))
        self.assertFalse(maps.osm_place_confirms_interest(place(1, "sport=martial_arts", "ABJJX"), "BJJ"))
        self.assertFalse(maps.osm_place_confirms_interest(place(1, "tourism=zoo", "Beachfront"), "beach"))

    def test_specific_bjj_request(self):
        gym = place(1, "sport=jiu-jitsu", "Gym", (("sport", "jiu-jitsu"),))
        self.assertFalse(maps.osm_place_confirms_interest(gym, "детский BJJ"))
