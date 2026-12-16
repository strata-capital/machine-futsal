from datetime import datetime, UTC, timedelta
import json
import pytest
from machine import core,provider,runtime
from machine.strata_ledger import *
from machine.config import VARIANTS

NOW=datetime(2026,1,1,12,tzinfo=UTC)

def raw(i=1,status="notstarted",variant="futsal",start=None):
    return {"id":i,"homeTeam":{"id":1,"name":"A"},"awayTeam":{"id":2,"name":"B"},
            "status":{"type":status},"startTimestamp":int((start or NOW+timedelta(hours=1)).timestamp()),
            "tournament":{"id":4,"name":"L","category":{"sport":{"slug":variant}}},
            "homeScore":{"current":3,"normaltime":3,"period1":25,"period2":25,"period3":25},
            "awayScore":{"current":0,"normaltime":0,"period1":10,"period2":15,"period3":20}}

def row(i=1,status="notstarted",variant="futsal",start=None):
    return provider.parse(raw(i,status,variant,start),variant,NOW)

def test_models():
    assert sum(core.poisson(3))==pytest.approx(1)
    assert sum(core.goal_probabilities(3,1))==pytest.approx(1)
    assert core.goal_probabilities(3,1)[0]>.5
    with pytest.raises(ValueError): core.poisson(0)
    with pytest.raises(ValueError): core.set_scores(0,25)
    with pytest.raises(ValueError): core.total_distribution(.5,7)
    for best in (3,5):
        d=core.total_distribution(.6,best,25,15)
        assert sum(p for _,p in d)==pytest.approx(1)
        line,p=core.over_line(d,.6)
        assert p>=.6 and line%1==.5
    with pytest.raises(ValueError): core.over_line([],0)
    with pytest.raises(ValueError): core.over_line([(1,.1)],.9)

def test_forecast_and_outcomes():
    for variant in ("futsal","ice-hockey","volleyball"):
        f=row(1,variant=variant)
        hist=[row(2,"finished",variant,NOW-timedelta(days=1))]
        p=core.predict(f,hist,NOW,.1)
        assert "selection" in p
        assert core.outcome(hist[0],p)["won"] in (True,False)
        assert core.outcome(f,p) is None
        assert core.outcome({**f,"status":"canceled"},p)["void"]
        assert core.predict(f,[],NOW,.6)["reason"]=="NO_USABLE_TEAM_EVIDENCE"
        assert core.predict(f,hist,NOW+timedelta(days=1),.6)["reason"]=="FIXTURE_NOT_PREMATCH"
        if variant=="volleyball":
            assert core.outcome({**hist[0],"sets":[]},p) is None
        else:
            assert core.predict(f,hist,NOW,.999999)["reason"]=="BELOW_PROBABILITY_FLOOR"
            assert core.predict(f,[{**hist[0],"regulation":None}],NOW,.6)["reason"]=="NO_REGULATION_HISTORY"
            assert core.outcome({**hist[0],"regulation":None},p) is None
            assert core.outcome({**hist[0],"regulation":(0,0)},p)["won"] is False
            assert core.outcome({**hist[0],"regulation":(0,2)},p)["won"] is False
    f=row()
    hist=row(2,"finished",start=NOW-timedelta(days=1))
    assert not core.history_for(f,[{**hist,"observed":NOW+timedelta(seconds=1)}],NOW)

def test_provider():
    x=raw(status="finished")
    del x["homeScore"]["normaltime"];del x["awayScore"]["normaltime"]
    assert provider.parse(x,"futsal",NOW)["regulation"]==(50,25)
    assert provider.parse(x,"field-hockey",NOW)["regulation"] is None
    with pytest.raises(ValueError): provider.integer(-1)
    with pytest.raises(ValueError): provider.parse({**x,"awayTeam":x["homeTeam"]},"futsal",NOW)
    v=raw(status="finished",variant="volleyball");v["homeScore"]["current"]=2
    with pytest.raises(ValueError): provider.parse(v,"volleyball",NOW)
    assert provider.schedule("futsal",NOW.date(),NOW,lambda _:{"events":[raw(),{}]})[1]
    assert provider.schedule("futsal",NOW.date(),NOW,lambda _: {})[1]
    assert provider.recent(row(),NOW,lambda _: {})[1]
    assert provider.recent(row(),NOW,lambda _: {"events":[raw(2,"finished","ice-hockey")]})==([],[])
    bad=raw();bad["awayTeam"]=bad["homeTeam"]
    assert provider.recent(row(),NOW,lambda _: {"events":[bad]})[1]
    assert provider.result("futsal","1",NOW,lambda _:{"event":raw()})["id"]=="futsal:1"

def test_http(monkeypatch):
    class Response:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self): return b'{"events":[]}'
    monkeypatch.setattr(provider,"urlopen",lambda *a,**k:Response())
    assert provider.get_json("/test")=={"events":[]}

def test_runtime(tmp_path,monkeypatch):
    variant=VARIANTS[0]
    monkeypatch.setattr(runtime,"VARIANTS",(variant,))
    monkeypatch.setattr(runtime,"MINIMUM",.1)
    f=raw(1,variant=variant)
    old=raw(2,"finished",variant,NOW-timedelta(days=1))
    def fetch(path):
        if "/scheduled-events/" in path: return {"events":[f,old]}
        if "/team/" in path: return {"events":[old]}
        return {"event":raw(1,"finished",variant)}
    path=tmp_path/"ledger"
    report=runtime.daily(path,NOW,fetch)
    assert report["published"]==1
    assert report["coverage"]["eligible"]==1 and report["coverage"]["analysed"]==1
    assert runtime.daily(path,NOW,fetch)["published"]==0
    assert runtime.settle(path,NOW,fetch)["settled"]==0
    now=NOW+timedelta(days=1)
    assert runtime.settle(path,now,lambda _: {})["errors"]
    assert runtime.settle(path,now,lambda _: {"event":f})["settled"]==0
    assert runtime.settle(path,now,fetch)["settled"]==1
    assert runtime.settle(path,now,fetch)["settled"]==0
    assert sum(x["n"] for x in runtime.scoreboard(path).values())==1
    assert runtime.daily(tmp_path/"bad",NOW,lambda _: {})["errors"]
    assert runtime.daily(tmp_path/"none",NOW,lambda p: {"events":[f]} if "/scheduled-events/" in p else {"events":[]})["abstentions"]
    def bad(*a): raise ValueError("invalid")
    monkeypatch.setattr(runtime,"predict",bad)
    assert runtime.daily(tmp_path/"model",NOW,fetch)["errors"]
    monkeypatch.setattr(runtime,"daily",lambda *a:{"errors":[]})
    monkeypatch.setattr("sys.argv",["machine","daily","--ledger",str(path)])
    assert runtime.main()==0

def test_ledger(tmp_path):
    p=tmp_path/"x"
    assert verify_ledger(p)==0
    e=append_event(p,event_id="x",event_type=POSITION_OPENED,payload={"position_id":"x"},occurred_at=NOW)
    assert append_event(p,event_id="x",event_type=POSITION_OPENED,payload={"position_id":"x"})==e
    assert opened_positions(read_events(p))=={"x":{"position_id":"x"}}
    assert settled_positions(read_events(p))=={}
    assert open_event_id("x")=="x:open" and settled_event_id("x")=="x:settled"
    with pytest.raises(ValueError): append_event(p,event_id="x",event_type="X",payload={"x":1})
    with pytest.raises(ValueError): append_event(p,event_id="",event_type="X",payload={"x":1})
    with pytest.raises(ValueError): append_event(p,event_id="y",event_type="X",payload={})
    with pytest.raises(ValueError): append_event(p,event_id="y",event_type="X",payload={"x":1},occurred_at=NOW.replace(tzinfo=None))
    original=p.read_text()
    value=json.loads(original)
    for broken in ([],{}, {**value,"occurred_at":"bad"}, {**value,"occurred_at":"2020-01-01"},
                   {**value,"payload":[]},{**value,"event_hash":"x"},
                   {**value,"previous_hash":"1"*64},{**value,"event_hash":"1"*64}):
        p.write_text(json.dumps(broken)+"\n")
        with pytest.raises(ValueError): read_events(p)
    for invalid in ("{", original+original):
        p.write_text(invalid)
        with pytest.raises(ValueError): read_events(p)
    p.write_text(original+"\n")
    assert verify_ledger(p)==1


def test_scientific_abstention_is_immutable_and_not_a_publication(tmp_path,monkeypatch):
    from machine import calibration
    variant="futsal"
    f=row(1,variant=variant)
    old=row(2,"finished",variant,NOW-timedelta(days=1))
    monkeypatch.setattr(runtime,"VARIANTS",(variant,))
    monkeypatch.setattr(runtime,"MINIMUM",.999999)
    monkeypatch.setattr(provider,"schedule",lambda *a: ([f],[]))
    monkeypatch.setattr(provider,"recent",lambda *a: ([old],[]))
    monkeypatch.setattr(provider,"result",lambda *a: {**f,"status":"finished","regulation":(3,0)})
    path=tmp_path/"research"
    first=runtime.daily(path,NOW)
    assert first["published"]==0 and first["research_recorded"]==1
    assert runtime.daily(path,NOW)["research_recorded"]==0
    assert not opened_positions(read_events(path))
    assert runtime.settle(path,NOW)["research_settled"]==0
    later=NOW+timedelta(days=1)
    result=runtime.settle(path,later)
    assert result["settled"]==0 and result["research_settled"]==1
    assert result["research_evidence"]["scored"]==1
    assert runtime.settle(path,later)["research_settled"]==0
    assert not settled_positions(read_events(path))
    assert calibration.states(read_events(path),NOW)=={}
    assert f["scope"] in calibration.states(read_events(path),later)
    assert runtime.scoreboard(path)=={}


def test_multi_source_and_history(monkeypatch):
    from machine import official_fpf,official_rfef,official_poland
    monkeypatch.setattr(official_poland,"schedule",lambda *a:([],[]))
    monkeypatch.setattr(official_rfef,"schedule",lambda *a:([],[]))
    portugal={**row(1),"home":"Sporting CP","away":"SL Benfica","provider_id":"fpf:example","id":"futsal:fpf:example"}
    duplicate={**row(2),"home":"Sporting","away":"Benfica"}
    spain={**row(3),"home":"Barça","away":"ElPozo Murcia","country":"Spain"}
    europe={**row(4),"home":"A","away":"C","competition":"UEFA Futsal Champions League"}
    national={**row(5),"home":"Portugal","away":"Spain","competition":"International Friendly"}
    monkeypatch.setattr(official_fpf,"schedule",lambda *a:([portugal],[]))
    monkeypatch.setattr(provider,"international_schedule",lambda *a:([duplicate,spain,europe,national],[]))
    rows,errors=provider.schedule("futsal",NOW.date(),NOW)
    assert not errors and rows==[portugal,spain,europe,national]
    assert provider.merge_schedules([portugal,portugal],[duplicate])[1]
    monkeypatch.setattr(provider,"international_schedule",lambda *a:([],["SCHEDULE_SOURCE_FAILED:futsal"]))
    assert provider.schedule("futsal",NOW.date(),NOW)==([portugal],["SCHEDULE_SOURCE_FAILED:futsal"])
    h1=raw(6,"finished",start=NOW-timedelta(days=1))
    h2=raw(7,"finished",start=NOW-timedelta(days=5))
    def history(path):
        return {"events":[h1],"hasNextPage":True} if path.endswith("/0") else {"events":[h2],"hasNextPage":False}
    rows,errors=provider.recent(row(),NOW,history)
    assert not errors and {r["id"] for r in rows}=={"futsal:6","futsal:7"}
    assert provider.recent(row(),NOW,lambda _:{"events":[h1],"hasNextPage":True})[1]
    old=raw(8,"finished",start=NOW-timedelta(days=150))
    assert provider.recent(row(),NOW,lambda _:{"events":[old],"hasNextPage":True})==([],[])

def test_schedule_failure_keeps_the_provider_answer():
    from urllib.error import HTTPError
    def refused(path): raise HTTPError("https://example.invalid",403,"Forbidden",{},None)
    def broken(path): return {}
    assert provider.international_schedule("futsal",NOW.date(),NOW,refused)==([],["SCHEDULE_SOURCE_FAILED:futsal:HTTP_403"]*3)
    assert provider.international_schedule("futsal",NOW.date(),NOW,broken)[1]==["SCHEDULE_SOURCE_FAILED:futsal:KeyError"]*3
