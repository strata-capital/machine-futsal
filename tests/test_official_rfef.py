from datetime import datetime,UTC,timedelta
import pytest
from machine import official_rfef as rfef,provider

NOW=datetime(2026,12,16,10,tzinfo=UTC)
def calendar():
    return """<h2>Jornada 1</h2>
    <div>11-09-2026 19:30</div><span>Finalizado</span><div>Team A</div><span>1</span><span>-</span><span>3</span><div>Team B</div>
    <h2>Jornada 11</h2>
    <div>16-12-2026 20:30</div><div>Team A</div><span>-</span><div>Team B</div>
    <h2>Jornada 12</h2><div>12-12-2026 17:00</div><span>Finalizado</span><span>DAZN España</span><div>Team B</div><span>2 - 2</span><div>Team A</div>"""

def test_calendar(monkeypatch):
    rows,errors=rfef.parse(calendar(),2027,NOW)
    assert not errors and len(rows)==3
    assert rows[0]["regulation"]==(1,3)
    assert rows[1]["status"]=="notstarted" and rows[1]["start"].hour==19
    assert rows[2]["regulation"]==(2,2)
    request=lambda _:calendar()
    fixtures,errors=rfef.schedule(NOW.date(),NOW,request)
    assert not errors and fixtures==[rows[1]]
    assert len(rfef.recent(fixtures[0],NOW,request)[0])==2
    assert rfef.result(fixtures[0]["provider_id"],NOW,request)==fixtures[0]
    with pytest.raises(ValueError): rfef.parse("<p>empty</p>",2027,NOW)
    with pytest.raises(ValueError): rfef.result("rfef:2027:2:missing",NOW,request)
    assert rfef.schedule(NOW.date(),NOW,lambda _:"empty")[1]
    assert rfef.recent(fixtures[0],NOW,lambda _:"empty")[1]
    assert rfef.parse(calendar().replace("Team B</div>\n    <h2>Jornada 12", "Team A</div>\n    <h2>Jornada 12"),2027,NOW)[1]
    monkeypatch.setattr(rfef,"recent",lambda *a: (rows,[]))
    monkeypatch.setattr(rfef,"result",lambda *a:rows[1])
    assert provider.recent(rows[1],NOW)==(rows,[])
    assert provider.result("futsal",rows[1]["provider_id"],NOW)==rows[1]

def test_fetch(monkeypatch):
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,*args): return calendar().encode()
    monkeypatch.setattr(rfef,"urlopen",lambda *a,**k:Response())
    rfef.fetch.cache_clear()
    assert rfef.fetch(2027)==calendar()
    with pytest.raises(ValueError): rfef.fetch(1800)
    rfef.fetch.cache_clear()
