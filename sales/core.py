from typing import Iterable, NamedTuple


class Event(NamedTuple):
    event_id: str
    day: str
    amount_kzt: int


class Daily(NamedTuple):
    purchases: int
    revenue_kzt: int


class IncrementalReport:

    def __init__(self) -> None:
        self._seen: set[str] = set()
        self.totals: dict[str, Daily] = {}

    def apply(self, batch: Iterable[Event]) -> None:
        for event in batch:
            if event.event_id in self._seen:
                continue
            self._seen.add(event.event_id)
            day_total = self.totals.get(event.day, Daily(0, 0))
            self.totals[event.day] = Daily(
                day_total.purchases + 1, day_total.revenue_kzt + event.amount_kzt
            )


def rebuild(history: Iterable[Event]) -> dict[str, Daily]:
    report: dict[str, Daily] = {}
    seen: set[str] = set()
    for event in history:
        if event.event_id in seen:
            continue
        seen.add(event.event_id)
        previous = report.get(event.day, Daily(0, 0))
        report[event.day] = Daily(
            previous.purchases + 1, previous.revenue_kzt + event.amount_kzt
        )
    return report
