"""Read-only official FPF runtime contract evidence."""
from datetime import datetime,UTC
from machine import official_fpf
now=datetime.now(UTC)
rows,errors=official_fpf.schedule(now.date(),now)
print("FPF_NORMALIZED",len(rows),"upcoming",sum(r["status"]=="notstarted" for r in rows),"errors",errors[:10])
for f in [r for r in rows if r["status"]=="notstarted"][:1]:
    hist,err=official_fpf.recent(f,now)
    print("FPF_HISTORY",len(hist),"finished",sum(r["status"]=="finished" for r in hist),"errors",err[:10])

from machine import provider
rows,errors=provider.schedule("futsal",now.date(),now)
print("COMBINED_SOURCES",len(rows),"competitions",sorted({r["competition"] for r in rows}),"errors",errors[:20])

from machine import official_rfef
rows,errors=official_rfef.schedule(now.date(),now)
print('RFEF_NORMALIZED',len(rows),'errors',errors[:10])

from machine import official_poland
try:
    calendar=official_poland.fetch(official_poland.season_for(now.date()))
    rows,errors=official_poland.parse(calendar,official_poland.season_for(now.date()),now)
    print("PL_NORMALIZED",len(rows),"finished",sum(r["status"]=="finished" for r in rows),"last",max(r["start"] for r in rows),"errors",errors[:10])
except (OSError,ValueError,TypeError) as exc:
    print("PL_NOT_CERTIFIED",type(exc).__name__,str(exc))
