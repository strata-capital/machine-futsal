from datetime import datetime,UTC
import pytest
from machine import official_fpf as fpf,provider
NOW=datetime(2026,12,15,12,tzinfo=UTC)
def row(home="Sporting Cp",away="Sl Benfica",score="",when="16 dez 20:30"):
    return '<div class="game"><div class="home-team">'+home+'</div><div class="'+('score ' if score else '')+'center">'+('<span>'+score+'</span>' if score else '')+'<span class="game-schedule">'+when+'</span></div><div class="away-team">'+away+'</div></div>'
def nav():
    return '<a class="past" href="/Competition/GetClassificationAndMatchesByFixture?fixtureId=1">1</a><a class="current" href="/Competition/GetClassificationAndMatchesByFixture?fixtureId=2">2</a><a href="/Competition/GetClassificationAndMatchesByFixture?fixtureId=3">3</a>'
def test_parser():
    comp="29817"
    rows,err=fpf.parse_round(row()+row("A","B","3 - 3","12 dez")+row("C","D","2 - 1","16 dez")+row("E","E"),comp,"2",NOW)
    assert len(rows)==3 and err
    assert rows[0]["status"]=="notstarted" and rows[0]["start"]==datetime(2026,12,16,20,30,tzinfo=UTC)
    assert rows[1]["status"]=="finished" and rows[1]["regulation"]==(3,3)
    assert rows[2]["status"]=="pending"
    assert fpf.parse_date("10 jan 19:00")[0].year==2027
    with pytest.raises(ValueError): fpf.parse_date("unknown")
    with pytest.raises(ValueError): fpf.parse_round("",comp,"2",NOW)
    with pytest.raises(ValueError): fpf.round_ids("999",lambda _:nav())
    with pytest.raises(ValueError): fpf.round_ids(comp,lambda _:"")
    with pytest.raises(ValueError): fpf.fetch("/not-allowed")
    assert len(fpf.page(nav()).rounds)==3
    assert fpf.parse_round(row()+row(score="2 - 1"),comp,"2",NOW)[1]
def test_routes(monkeypatch):
    monkeypatch.setattr(fpf,"COMPETITIONS",{"29817":"Liga Placard"})
    def request(path):
        if path=="/Competition": return '<a href="/Competition/Details?competitionId=29817&amp;seasonId=106">LIGA PLACARD</a>'
        return nav() if "Details" in path else row(score="4 - 2",when="12 dez") if path.endswith("=1") else row()
    rows,errors=fpf.schedule(NOW.date(),NOW,request)
    assert len(rows)==2 and not errors
    f=rows[0]
    assert fpf.recent(f,NOW,request)[0][0]["regulation"]==(4,2)
    assert fpf.result(f["provider_id"],NOW,request)==f
    with pytest.raises(ValueError): fpf.result("fpf:106:29817:2:missing",NOW,request)
    with pytest.raises(ValueError): fpf.result("bad:1:29817:2:missing",NOW,request)
    def fail(_): raise OSError()
    assert fpf.schedule(NOW.date(),NOW,fail)[1]
    assert fpf.recent(f,NOW,fail)[1]
    monkeypatch.setattr(fpf,"schedule",lambda *a:(rows,[]))
    monkeypatch.setattr(fpf,"recent",lambda *a:(rows,[]))
    monkeypatch.setattr(fpf,"result",lambda *a:f)
    from machine import official_rfef,official_poland
    monkeypatch.setattr(official_poland,"schedule",lambda *a:([],[]))
    monkeypatch.setattr(official_rfef,"schedule",lambda *a:([],[]))
    monkeypatch.setattr(provider,"international_schedule",lambda *a:([],[]))
    assert provider.schedule("futsal",NOW.date(),NOW)==(rows,[])
    assert provider.recent(f,NOW)==(rows,[])
    assert provider.result("futsal",f["provider_id"],NOW)==f
    class Resp:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):return nav().encode()
    monkeypatch.setattr(fpf,"urlopen",lambda *a,**k:Resp())
    fpf.fetch.cache_clear()
    assert fpf.fetch("/Competition/Details?competitionId=29817&seasonId=106")==nav()


def test_autonomous_rollover_and_historical_settlement(monkeypatch):
    monkeypatch.setattr(fpf,"COMPETITIONS",{"29817":"Liga Placard"})
    future=datetime(2027,12,15,12,tzinfo=UTC)
    index='<select><option value="107">2027-2028</option></select><a href="/Competition/Details?competitionId=39999&amp;seasonId=107">LIGA PLACARD</a>'
    def request(path):
        if path=="/Competition": return index
        if "Details" in path: return nav()
        return row()
    rows,errors=fpf.schedule(future.date(),future,request)
    assert rows and not errors
    assert rows[0]["start"].year==2027
    assert rows[0]["provider_id"].startswith("fpf:107:39999:")
    assert rows[0]["provider_id"].endswith(":2027")
    assert fpf.result(rows[0]["provider_id"],future,request)["id"]==rows[0]["id"]
    historical,_=fpf.parse_round(row(),"29817","2",NOW)
    assert fpf.result(historical[0]["provider_id"],future,request)["id"]==historical[0]["id"]
    assert fpf.schedule(future.date(),future,lambda _:index.replace("2027-2028","2026-2027"))[1]


def test_rescheduled_past_round_is_acquired(monkeypatch):
    monkeypatch.setattr(fpf,"COMPETITIONS",{"29817":"Liga Placard"})
    def request(path):
        if path=="/Competition": return '<a href="/Competition/Details?competitionId=29817&amp;seasonId=106">LIGA PLACARD</a>'
        if "Details" in path: return nav()
        return row("A","B",when="16 dez 20:30") if path.endswith("=1") else row("C","D",when="20 dez 20:30")
    rows,errors=fpf.schedule(NOW.date(),NOW,request)
    assert not errors and len(rows)==1 and rows[0]["home"]=="A"
    def failing(path):
        if path.endswith("fixtureId=2"): raise OSError()
        return request(path)
    rows,errors=fpf.schedule(NOW.date(),NOW,failing)
    assert len(rows)==1 and errors==["FPF_ROUND_FAILED:29817:2"]


def test_explicit_unscheduled_and_numeric_date():
    assert fpf.parse_date("16/12/2026 20:30")[0]==datetime(2026,12,16,20,30,tzinfo=UTC)
    with pytest.raises(ValueError): fpf.parse_date("16/12/2025 20:30")
    assert fpf.parse_round(row(when="A designar"),"29817","2",NOW)==([],[])
    rows,errors=fpf.parse_round(row()+row("A","B",when="unrecognised"),"29817","2",NOW)
    assert len(rows)==1 and errors==["FPF_EVENT_UNVERIFIED:2:FPF_UNKNOWN_DATE"]
