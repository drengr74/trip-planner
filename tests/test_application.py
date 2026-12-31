from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch
from urllib.error import URLError

from support import DEST, SETTINGS, TRIP, OfflineCase, crew_output, place, research
from trip_planner import crew, geocode, routes_osrm, service, streamlit_app as ui
from trip_planner.trip import ValidationError


class ApplicationTests(OfflineCase):
    def test_legacy_crew(self):
        with patch.object(crew, "create_crew_with_state", return_value=(Mock(), {})) as create:
            actual = crew.create_crew(TRIP, DEST)
            self.assertIs(actual, create.return_value[0])

    def test_legacy_plan(self):
        output = crew_output("День 1\n- Museum node/1")
        instance = Mock()
        instance.kickoff.return_value = output
        with patch.object(service, "create_crew_with_state", return_value=(instance, research([place()]))):
            result = service.plan_trip(TRIP, DEST)
        self.assertIs(result, output)
        self.assertEqual(len(result.tasks_output), 3)
        self.assertIn("День 2", result.raw)

    def test_model_failure_message(self):
        instance = Mock()
        instance.kickoff.side_effect = RuntimeError("FAKE_TOKEN")
        with patch.object(service, "create_crew_with_state", return_value=(instance, {})):
            with self.assertRaises(service.PlanningError) as caught:
                service.plan_trip(TRIP, DEST)
        self.assertNotIn("FAKE_TOKEN", str(caught.exception))

    def test_transport_failure_messages(self):
        with patch.object(geocode, "urlopen", side_effect=URLError("FAKE_TOKEN")):
            with self.assertRaises(geocode.GeocodeError) as caught:
                geocode.search_destination_candidates("Krabi", SETTINGS)
        self.assertNotIn("FAKE_TOKEN", str(caught.exception))
        with patch.object(routes_osrm, "urlopen", side_effect=URLError("FAKE_TOKEN")):
            with self.assertRaises(routes_osrm.RoutesError) as caught:
                routes_osrm.travel_time(7, 98, 8, 99, settings=SETTINGS)
        self.assertNotIn("FAKE_TOKEN", str(caught.exception))

    def test_changed_origin(self):
        state = {"route_origin": DEST, "origin_search_query": "Krabi"}
        with patch.object(ui, "st", SimpleNamespace(session_state=state)):
            self.assertIs(ui._origin_for_plan("krabi"), DEST)
            with self.assertRaises(ValidationError):
                ui._origin_for_plan("Phuket")
            ui._clear_city_selection(ui._ORIGIN_SLOT)
            self.assertIsNone(ui._origin_for_plan("Krabi"))

    def test_city_change_invalidates_plan(self):
        for slot in (ui._ORIGIN_SLOT, ui._DESTINATION_SLOT):
            st = MagicMock()
            st.session_state = {"trip": TRIP, "crew_result": object()}
            st.selectbox.return_value = ui._CITY_PLACEHOLDER
            result = SimpleNamespace(query="Krabi", status=ui.DestinationSearchStatus.SETTLEMENTS,
                                     message="", settlements=(DEST,), similar_settlements=(DEST,))
            with patch.object(ui, "st", st), patch.object(ui, "_place_label", return_value="Krabi"):
                ui._show_search_panel(slot, result)
                self.assertEqual(len(st.selectbox.call_args_list), 2)
                for call in st.selectbox.call_args_list:
                    st.session_state.update(trip=TRIP, crew_result=object())
                    call.kwargs["on_change"]()
                    self.assertNotIn("trip", st.session_state)
                    self.assertNotIn("crew_result", st.session_state)

    def test_changed_destination_blocks_stale_plan(self):
        st = MagicMock()
        st.session_state = {"route_destination": DEST, "destination_search_query": "Krabi",
                            "trip": TRIP, "crew_result": object()}
        st.columns.side_effect = lambda count: [MagicMock() for _ in range(count if isinstance(count, int) else len(count))]
        st.text_input.return_value = "Phuket"
        st.form_submit_button.side_effect = lambda title: title == "Составить план"
        with patch.object(ui, "st", st), patch.object(ui, "plan_trip_with_view") as build:
            ui.main()
        build.assert_not_called()
        st.error.assert_called_once()
        self.assertNotIn("crew_result", st.session_state)

    def test_skipped_research(self):
        output = crew_output("День 1\n- Unknown node/1")
        view = service._attach_saved_blocks(output, {}, TRIP)
        self.assertEqual(view.interests[0].interest, TRIP.interests[0])
        self.assertFalse(view.interests[0].confirmed)
        self.assertIn("не проверены", view.interests[0].status)
        self.assertTrue(view.remarks)
