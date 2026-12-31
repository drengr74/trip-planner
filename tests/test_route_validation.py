from support import OfflineCase, place, render, research
from trip_planner.plan_view import NO_REMARKS, useful_remarks


class RouteTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.state = research([place(), place(2, name="Gallery")])

    def check_warning(self, itinerary, expected, **kwargs):
        view, raw = render(self.state, itinerary, **kwargs)
        self.assertIn(expected, " ".join(view.remarks).lower())
        self.assertNotIn(NO_REMARKS, raw)
        self.assertIn(expected, raw.lower())

    def test_duplicate(self):
        self.check_warning("День 1\n- Museum node/1\nДень 2\n- Museum node/1", "повтор")

    def test_unknown(self):
        self.check_warning("День 1\n- Museum node/1\nДень 2\n- Extra way/999", "way/999")

    def test_missing_day(self):
        self.check_warning("День 1\n- Museum node/1", "день 2")

    def test_empty_day(self):
        self.check_warning("День 1\n- Museum node/1\nДень 2\nдля этого дня подходящих точек не найдено", "день 2")

    def test_unstructured(self):
        self.check_warning("Museum node/1", "дн")

    def test_missing_id(self):
        self.check_warning("День 1\n- Museum\nДень 2\n- Gallery node/2", "museum")

    def test_agent_warnings(self):
        for warning in ("День 2: координаты неверно указаны", "Координаты неверно указаны",
                        "Стоимость указана без источника.", "OSRM вернул другой результат."):
            with self.subTest(warning=warning):
                self.assertIn(warning, useful_remarks("- " + warning))

    def test_valid(self):
        view, raw = render(self.state, "## День 1\n- Museum node/1\n**День 2**\n- Gallery node/2")
        self.assertFalse(view.remarks)
        self.assertIn(NO_REMARKS, raw)
        self.assertIn("1000 THB", view.budget)

    def test_transfer_before_point(self):
        route = "День 1\n- Междугородний переезд: 30 мин\n- Museum node/1\n8.00000, 98.00000"
        view, _ = render(self.state, route)
        self.assertIn("Museum node/1", view.itinerary)
        self.assertIn("8.00000, 98.00000", view.itinerary)
        self.assertNotIn("Междугородний", view.itinerary)

    def test_equal_time(self):
        time = "Расчётное время: 15 мин (расчётная оценка на авто по OSRM)."
        self.state["intercity"] = "Междугородний участок A → B.\n" + time
        view, raw = render(self.state, "День 1\n- Museum node/1\n" + time)
        self.assertIn(time, view.itinerary)
        self.assertEqual(raw.count(time), 2)

    def test_missing_reviewer(self):
        self.check_warning("День 1\n- Museum node/1\nДень 2\n- Gallery node/2", "неполная", review="")

    def test_transfer_echo_once(self):
        transfer = "Междугородний участок A → B.\nРасчётные шаги OSRM\n- 4 — Main"
        self.state["intercity"] = transfer
        view, raw = render(self.state, "День 1\n" + transfer + "\n- Museum node/1")
        self.assertIn("Museum node/1", view.itinerary)
        self.assertEqual(raw.count("4 — Main"), 1)

    def test_inline_point(self):
        view, _ = render(self.state, "День 1 — Museum node/1\nДень 2 — Gallery node/2")
        self.assertFalse(view.remarks)
