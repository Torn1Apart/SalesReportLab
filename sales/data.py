import csv
import io
import re
from datetime import datetime, timezone

from .core import Event


COLUMNS = ("batch_id", "event_id", "purchased_at", "amount_kzt")
WHOLE_NUMBER = re.compile(r"[0-9]+")
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def load_batches(text: str) -> list[list[Event]]:
    """Read positive, nondecreasing batch IDs. Reject a conflicting ID atomically."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    batches: list[list[Event]] = []
    known: dict[str, Event] = {}
    last_batch = 0
    try:
        if tuple(next(reader, ())) != COLUMNS:
            raise ValueError(f"Expected the CSV header {','.join(COLUMNS)}.")
        for row in reader:
            if not row:
                continue
            if len(row) != len(COLUMNS):
                raise ValueError("Expected four columns.")
            group, event_id, timestamp, amount = (field.strip() for field in row)
            if not WHOLE_NUMBER.fullmatch(group) or int(group) < 1:
                raise ValueError("batch_id must be a positive integer.")
            batch_id = int(group)
            if batch_id < last_batch:
                raise ValueError("batch_id must be in nondecreasing arrival order.")
            if not event_id:
                raise ValueError("event_id is required.")
            if not WHOLE_NUMBER.fullmatch(amount):
                raise ValueError("amount_kzt must be a nonnegative whole number.")
            if not TIMESTAMP.fullmatch(timestamp):
                raise ValueError("purchased_at needs an ISO timestamp with Z or a UTC offset.")
            instant = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
            day = instant.astimezone(timezone.utc).date().isoformat()
            event = Event(event_id, day, int(amount))
            if event != known.setdefault(event_id, event):
                raise ValueError(f"Conflicting UTC day or amount for event_id {event_id!r}.")
            if batch_id != last_batch:
                batches.append([])
                last_batch = batch_id
            batches[-1].append(event)
    except (ValueError, OverflowError, csv.Error) as error:
        raise ValueError(f"CSV line {reader.line_num or 1}: {error}") from error
    if not batches:
        raise ValueError("The CSV must contain at least one delivery.")
    return batches
