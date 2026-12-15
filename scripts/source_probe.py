from datetime import datetime,UTC
from machine.config import VARIANTS
from machine.provider import get_json,parse
now=datetime.now(UTC)
for variant in VARIANTS:
    try:
        data=get_json(f"/sport/{variant}/scheduled-events/{now.date()}")
        rows=[parse(event,variant,now) for event in data["events"]]
        print(variant, "events:",len(rows),"source_status:","AVAILABLE" if rows else "EMPTY")
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print(variant,"source_status:NOT_CERTIFIED",type(exc).__name__)
