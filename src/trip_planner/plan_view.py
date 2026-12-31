"""Результат планирования по вкладкам: исследование, маршрут, проверка.

Данные берутся из уже сохранённого состояния запуска и ответов агентов.
Новых запросов и новых сведений здесь нет.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .maps_tools import (
    INTEREST_MATCH_TITLE,
    ROUTE_CHECK_TITLE,
    _fold_match_text,
    _ids_in_text,
    _present_days,
    build_route_structure,
)
from .trip import (
    EXPENSE_CATEGORIES,
    TripRequest,
    budget_mode_label,
    category_label,
    format_amount,
)
from .web_search import (
    OSM_INTEREST_CONFIRMED,
    OSM_SEARCH_FAILED,
    WEB_BLOCK_TITLE,
    WEB_EMPTY,
    WEB_NOT_ON_TOPIC,
    WEB_UNAVAILABLE,
)

TAB_TITLES = ("Исследование", "Маршрут", "Проверка")
INTERCITY_TITLE = "Переезд между городами"
BUDGET_TITLE = "Бюджет и что осталось проверить"
NO_REMARKS = "Замечаний с конкретным противоречием нет."

_SUCCESS = re.compile(
    r"(?i)(?:ошибок нет|замечаний нет|нарушений нет|без нарушений|"
    r"пустых дней нет|повторов нет|все дни заполнены|всё верно|все верно)[.!]?"
)
_ROUTE_NOTICE = re.compile(
    r"(?i)^(?:переезд между городами|междугородн\w* (?:участок|переезд|дорог\w*))\b"
)
_INTERCITY_HINTS = (
    (
        " Число минут, километры и номера дорог между городами не указывай.",
        "",
    ),
    (
        "Маршрут OSRM driving не получен: число минут, километры "
        "и номера дорог между городами не указывай.",
        "Маршрут OSRM driving не получен.",
    ),
)


@dataclass(frozen=True)
class PlaceView:
    name: str
    osm_id: str
    coordinates: str
    distance_m: int | None
    category: str


@dataclass(frozen=True)
class WebLink:
    title: str
    url: str
    snippet: str


@dataclass(frozen=True)
class InterestView:
    interest: str
    status: str
    confirmed: bool
    places: tuple[PlaceView, ...]
    web: tuple[WebLink, ...]
    web_message: str


@dataclass(frozen=True)
class PlanView:
    interests: tuple[InterestView, ...]
    route_places: tuple[PlaceView, ...]
    all_places: tuple[PlaceView, ...]
    itinerary: str
    intercity: str
    remarks: tuple[str, ...]
    budget: str


def _place_from_record(item: dict[str, object]) -> PlaceView:
    distance = item.get("distance_m")
    return PlaceView(
        name=str(item.get("name") or "").strip(),
        osm_id=str(item.get("osm_id") or "").strip(),
        coordinates=str(item.get("coordinates") or "").strip(),
        distance_m=distance if isinstance(distance, int) else None,
        category=str(item.get("category") or "").strip(),
    )


def _all_places(state: dict[str, object]) -> tuple[PlaceView, ...]:
    records = state.get("shown_places")
    if not isinstance(records, list):
        return ()
    return tuple(
        _place_from_record(item) for item in records if isinstance(item, dict)
    )


def _interest_groups(match_text: str) -> list[tuple[str, str, list[str]]]:
    """Интерес, строка статуса OSM и строки мест. Правило сопоставления не входит."""
    groups: list[tuple[str, str, list[str]]] = []
    for line in match_text.splitlines():
        stripped = line.strip()
        if (
            not stripped
            or stripped == INTEREST_MATCH_TITLE
            or stripped.startswith("Правило сопоставления:")
        ):
            continue
        if stripped.startswith("По интересу «") and "»: " in stripped:
            interest = stripped.split("«", 1)[1].split("»", 1)[0]
            groups.append((interest, stripped, []))
            continue
        if groups:
            groups[-1][2].append(stripped)
    return groups


def _budget_section(trip: TripRequest) -> str:
    included = [category_label(key) for key in trip.expense_categories]
    excluded = [
        label for key, label in EXPENSE_CATEGORIES if key not in trip.expense_categories
    ]
    return "\n".join(
        (
            (
                f"Бюджет: {format_amount(trip.budget_amount)} {trip.currency} "
                f"{budget_mode_label(trip.budget_mode)}."
            ),
            (
                f"Потолок на поездку: {format_amount(trip.budget_limit())} "
                f"{trip.currency}."
            ),
            f"В бюджет входит: {', '.join(included)}.",
            f"Вне бюджета: {', '.join(excluded) if excluded else 'нет'}.",
            "Достаточность бюджета подтвердить нельзя: цены не проверены.",
            "Цены, расписания и наличие мест не подтверждены. Сверьте их сами перед поездкой.",
        )
    )


def _interest_places(
    lines: list[str],
    by_id: dict[str, PlaceView],
) -> tuple[PlaceView, ...]:
    places: list[PlaceView] = []
    for index, line in enumerate(lines):
        if not line.startswith("- "):
            continue
        parts = [part.strip() for part in line[2:].split(" | ")]
        osm_id = parts[1] if len(parts) > 1 else ""
        known = by_id.get(osm_id)
        if known is not None:
            places.append(known)
            continue
        following = lines[index + 1] if index + 1 < len(lines) else ""
        coordinates = following if re.fullmatch(r"-?\d+\.\d{5}, -?\d+\.\d{5}", following) else ""
        places.append(
            PlaceView(
                name=parts[0],
                osm_id=osm_id,
                coordinates=coordinates,
                distance_m=None,
                category=parts[2] if len(parts) > 2 else "",
            )
        )
    return tuple(places)


def _web_for_interest(
    interest: str,
    state: dict[str, object],
) -> tuple[tuple[WebLink, ...], str]:
    records = state.get("web_candidates")
    if not isinstance(records, list):
        return (), WEB_NOT_ON_TOPIC
    key = _fold_match_text(interest)
    record = next(
        (
            item
            for item in records
            if isinstance(item, dict)
            and _fold_match_text(str(item.get("interest") or "")) == key
        ),
        None,
    )
    if not isinstance(record, dict):
        return (), WEB_NOT_ON_TOPIC
    status = record.get("status")
    if status == "unavailable":
        return (), WEB_UNAVAILABLE
    if status == "empty":
        return (), WEB_EMPTY
    selections = state.get("web_selected_urls")
    selected = selections.get(key, ()) if isinstance(selections, dict) else ()
    by_url: dict[str, WebLink] = {}
    for source in record.get("sources", []):
        if not isinstance(source, dict) or source.get("url") not in selected:
            continue
        url = source["url"]
        by_url.setdefault(url, WebLink(
            title=str(source.get("title") or ""),
            url=url,
            snippet=str(source.get("snippet") or ""),
        ))
    links = tuple(by_url.values())[:3]
    if not links:
        return (), WEB_NOT_ON_TOPIC
    return links, ""


def _interests(
    state: dict[str, object],
    by_id: dict[str, PlaceView],
) -> tuple[InterestView, ...]:
    saved = state.get("interest_matches")
    groups = _interest_groups(saved if isinstance(saved, str) else "")
    views: list[InterestView] = []
    for interest, status_line, lines in groups:
        status = status_line.split("»: ", 1)[-1]
        confirmed = OSM_INTEREST_CONFIRMED in status
        web: tuple[WebLink, ...] = ()
        message = ""
        if not confirmed and status != OSM_SEARCH_FAILED:
            web, message = _web_for_interest(interest, state)
        views.append(
            InterestView(
                interest=interest,
                status=status,
                confirmed=confirmed,
                places=_interest_places(lines, by_id) if confirmed else (),
                web=web,
                web_message=message,
            )
        )
    return tuple(views)


def _route_places(
    itinerary: str,
    by_id: dict[str, PlaceView],
) -> tuple[PlaceView, ...]:
    seen: list[str] = []
    for osm_id in _ids_in_text(itinerary):
        if osm_id in by_id and osm_id not in seen:
            seen.append(osm_id)
    return tuple(by_id[osm_id] for osm_id in seen)


def user_intercity(text: str) -> str:
    """Строка OSRM-переезда без служебных указаний агенту."""
    result = text
    for old, new in _INTERCITY_HINTS:
        result = result.replace(old, new)
    return result.strip()


def _strip_intercity_echo(itinerary: str, intercity: str) -> str:
    """В днях не остаётся копия переезда: его строки показываются один раз отдельно."""
    def plain(line: str) -> str:
        return line.strip().lstrip("#>*- ").strip("*_ ")

    # Только непрерывная копия переезда под его заголовком.
    # Совпадающие минуты у дневной точки должны сохраниться.
    echo = {plain(line) for line in intercity.splitlines() if line.strip()}
    kept: list[str] = []
    in_transfer = False
    for line in itinerary.splitlines():
        value = plain(line)
        if _ROUTE_NOTICE.match(value) and not _ids_in_text(line):
            in_transfer = True
            continue
        if in_transfer and value in echo and not _ids_in_text(line):
            continue
        in_transfer = False
        kept.append(line)
    return "\n".join(kept)


def useful_remarks(review: str) -> tuple[str, ...]:
    """Только замечания с конкретным противоречием. Успешные проверки не показываются."""
    seen: set[str] = set()
    kept: list[str] = []
    for line in review.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        text = re.sub(r"^(?:[-*•]\s+|\d+[.)]\s+)", "", stripped).strip()
        text = text.strip("#*_ ").strip()
        if not text or text.endswith(":"):
            continue
        if text in (ROUTE_CHECK_TITLE, INTEREST_MATCH_TITLE, INTERCITY_TITLE, BUDGET_TITLE):
            continue
        if _SUCCESS.fullmatch(text) or text == NO_REMARKS:
            continue
        key = _fold_match_text(text)
        if key in seen:
            continue
        seen.add(key)
        kept.append(text)
    return tuple(kept)


def build_plan_view(
    *,
    itinerary: str,
    review: str,
    state: dict[str, object],
    trip: TripRequest,
    catalog: list[dict[str, object]] | None,
) -> PlanView:
    all_places = _all_places(state)
    by_id = {place.osm_id: place for place in all_places if place.osm_id}
    raw_intercity = state.get("intercity")
    intercity = user_intercity(raw_intercity) if isinstance(raw_intercity, str) else ""
    days = _present_days(
        _strip_intercity_echo(itinerary, intercity),
        list(catalog or []),
    )
    report = build_route_structure(days, trip.days, catalog)
    warnings = list(report.warnings)
    interests = _interests(state, by_id)
    if trip.interests and not interests:
        missing = "Результаты поиска OSM не получены. Интересы не проверены."
        interests = tuple(InterestView(item, missing, False, (), (), "") for item in trip.interests)
        warnings.append(missing)
    if state.get("osm_error"):
        warnings.insert(0, str(state["osm_error"]))
    if not review.strip():
        warnings.append("Ответ проверяющего не получен. Проверка неполная.")
    warnings.extend(useful_remarks(review))
    return PlanView(
        interests=interests,
        route_places=_route_places(days, by_id),
        all_places=all_places,
        itinerary=days,
        intercity=intercity or "Переезд между городами не посчитан.",
        remarks=tuple(dict.fromkeys(warnings)),
        budget=_budget_section(trip),
    )


def place_details(place: PlaceView) -> str:
    """OSM ID, категория и расстояние — каждое по одному разу."""
    parts = [f"OSM ID {place.osm_id}"] if place.osm_id else []
    if place.category:
        parts.append(place.category)
    if place.distance_m is not None:
        parts.append(f"{place.distance_m} м от центра")
    return " · ".join(parts)


def format_plan_text(view: PlanView) -> str:
    """Тот же результат для консоли: три части в порядке вкладок."""
    research: list[str] = []
    for item in view.interests:
        research.append(f"Интерес «{item.interest}»: {item.status}")
        research.extend(f"- {place.name} ({place.osm_id})" for place in item.places)
        if not item.confirmed:
            if item.web:
                research.append(WEB_BLOCK_TITLE)
                for link in item.web:
                    research.append(f"- {link.title} | {link.url} | {link.snippet}")
            elif item.web_message:
                research.append(item.web_message)
    research.append("Места для маршрута:")
    if not view.route_places:
        research.append("В маршруте нет мест с OSM ID из найденных.")
        research.append("Найденные места вне маршрута:")
    for place in view.route_places or view.all_places:
        research.append(f"- {place.name} | {place_details(place)}")
        if place.coordinates:
            research.append(place.coordinates)
    remarks = "\n".join(f"- {line}" for line in view.remarks) or NO_REMARKS
    parts = (
        (TAB_TITLES[0], "\n".join(research)),
        (TAB_TITLES[1], f"{view.itinerary}\n\n{INTERCITY_TITLE}\n{view.intercity}"),
        (TAB_TITLES[2], f"{remarks}\n\n{BUDGET_TITLE}\n{view.budget}"),
    )
    return "\n\n".join(f"== {title} ==\n{body.strip()}" for title, body in parts)
