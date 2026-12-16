from datetime import datetime,UTC
import pytest
from machine import official_poland as pl,provider
NOW=datetime(2026,12,16,10,tzinfo=UTC)
def calendar():
    return """<h6>1 kolejka</h6><div>05.09.2026 Sobota</div>
    <div>18:00</div><div>Team A</div><span>3</span><span>1</span><div>Team B</div><a>Sprawozdanie</a>
    <h6>2 kolejka</h6><div>16.12.2026 Środa</div><div>18:00</div><div>Team A</div><span>--</span><div>Team B</div>
    <h6>3 kolejka</h6><div>18.12.2026 Piątek</div><div>00:00</div><div>Team B</div><span>--</span><div>Team A</div>"""
def test_calendar(monkeypatch):
    rows,errors=pl.parse(calendar(),2026,NOW)
    assert not errors and len(rows)==3
    assert rows[0]["regulation"]==(3,1)
    assert rows[1]["status"]=="notstarted" and rows[1]["start"].hour==17
    assert rows[2]["status"]=="pending"
    request=lambda _:calendar()
    fixtures,errors=pl.schedule(NOW.date(),NOW,request)
    assert not errors and fixtures==rows[1:]
    assert pl.recent(fixtures[0],NOW,request)==([rows[0]],[])
    assert pl.result(fixtures[0]["provider_id"],NOW,request)==fixtures[0]
    with pytest.raises(ValueError): pl.result("pl:2026:2:missing",NOW,request)
    assert pl.schedule(NOW.date(),NOW,lambda _:"empty")[1]
    assert pl.recent(fixtures[0],NOW,lambda _:"empty")[1]
    assert pl.schedule(datetime(2027,1,1,tzinfo=UTC).date(),NOW,request)[1]
    assert pl.parse(calendar().replace("Sprawozdanie","LIVE"),2026,NOW)[0][0]["regulation"] is None
    assert pl.parse(calendar().replace("Team B</div><a>","Team A</div><a>"),2026,NOW)[1]
    monkeypatch.setattr(pl,"recent",lambda *a: (rows,[]))
    monkeypatch.setattr(pl,"result",lambda *a:rows[1])
    assert provider.recent(rows[1],NOW)==(rows,[])
    assert provider.result("futsal",rows[1]["provider_id"],NOW)==rows[1]
def test_fetch(monkeypatch):
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,*args): return calendar().encode()
    monkeypatch.setattr(pl,"urlopen",lambda *a,**k:Response())
    pl.fetch.cache_clear()
    assert pl.fetch(2026)==calendar()
    with pytest.raises(ValueError): pl.fetch(1800)
    pl.fetch.cache_clear()
