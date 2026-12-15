"""Read-only official FPF runtime contract evidence."""
from datetime import datetime,UTC
from machine import official_fpf
now=datetime.now(UTC)
rows,errors=official_fpf.schedule(now.date(),now)
print("FPF_NORMALIZED",len(rows),"upcoming",sum(r["status"]=="notstarted" for r in rows),"errors",errors[:10])
for f in [r for r in rows if r["status"]=="notstarted"][:1]:
    hist,err=official_fpf.recent(f,now)
    print("FPF_HISTORY",len(hist),"finished",sum(r["status"]=="finished" for r in hist),"errors",err[:10])
