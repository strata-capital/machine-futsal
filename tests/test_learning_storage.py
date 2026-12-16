from datetime import datetime,UTC,timedelta
from types import SimpleNamespace
import json
import pytest
from machine import calibration,storage,runtime
from machine.strata_ledger import append_event,read_events,POSITION_OPENED,POSITION_SETTLED
NOW=datetime(2026,1,1,tzinfo=UTC)

def test_calibration():
    assert calibration.adjust(.6,0)==pytest.approx(.6)
    assert calibration.fit([])["status"]=="IDENTITY"
    short=[(NOW+timedelta(days=i),NOW+timedelta(days=i,hours=1),.6,1) for i in range(12)]
    assert calibration.fit(short)["status"]=="IDENTITY"
    rows=[(NOW+timedelta(days=i),NOW+timedelta(days=i,hours=1),.6,1) for i in range(48)]
    assert calibration.fit(rows)["status"]=="PROMOTED"
    rows=[(t,s,p,i%2) for i,(t,s,p,y) in enumerate(rows)]
    assert calibration.fit(rows)["status"] in ("IDENTITY","PROMOTED")
    rows=[(t,s,p,int(p>.5)) for t,s,p,y in rows]
    rows=[(t,s,.5,i%2) for i,(t,s,p,y) in enumerate(rows)]
    assert calibration.fit(rows)["reason"]=="HOLDOUT_NOT_IMPROVED"

def payload():
    return {"position_id":"x","event_id":"e","variant":"futsal","scope":"futsal:1","competition":"C",
            "event_at":(NOW+timedelta(hours=1)).isoformat(),"generated_at":NOW.isoformat(),
            "home_team":"A","away_team":"B","home_id":"1","away_id":"2","provider_id":"e",
            "market":"MATCH_WINNER","selection":"1","line":None,"probability":.6,"model":"v1",
            "market_scope":"REGULATION"}

def test_projection(tmp_path,monkeypatch):
    p=payload()
    assert storage.prediction_row(p)["subject_team"]=="A"
    assert storage.prediction_row({**p,"selection":"2"})["subject_team"]=="B"
    assert storage.prediction_row({**p,"market":"GAME_TOTAL_OVER","line":170.5})["selection"]=="OVER 170.5"
    r={"position_id":"x","won":True,"settled_at":(NOW+timedelta(hours=2)).isoformat()}
    assert storage.outcome_row(r)["won"] is True
    assert storage.outcome_row({**r,"won":None,"void":True})["metadata"]["void"]
    path=tmp_path/"ledger"
    append_event(path,event_id="x:open",event_type=POSITION_OPENED,payload=p,occurred_at=NOW)
    append_event(path,event_id="x:settled",event_type=POSITION_SETTLED,payload=r,occurred_at=NOW+timedelta(hours=2))
    assert calibration.states(read_events(path),NOW+timedelta(days=1))["futsal:1"]["status"]=="IDENTITY"
    assert calibration.states(read_events(path),NOW)=={}
    monkeypatch.delenv("SUPABASE_URL",raising=False)
    with pytest.raises(RuntimeError): storage.Projection()
    monkeypatch.setenv("SUPABASE_URL","https://example.com")
    monkeypatch.setenv("SUPABASE_SECRET_KEY","eyJtest")
    calls=[]
    class Resp:
        status=201
        def __enter__(self): return self
        def __exit__(self,*args): pass
    def send(req,timeout):
        calls.append((req.full_url,json.loads(req.data),req.headers))
        return Resp()
    monkeypatch.setattr(storage,"urlopen",send)
    store=storage.Projection()
    store.sync(read_events(path))
    store.diagnostic("daily","SUCCESS",0,{})
    assert len(calls)==3
    assert calls[0][1][0]["odds"] is None
    assert calls[0][2]["Authorization"]=="Bearer eyJtest"
    Resp.status=500
    with pytest.raises(RuntimeError): store.send("predictions",[{"prediction_id":"x"}],"prediction_id")
    orphan=tmp_path/"orphan"
    append_event(orphan,event_id="x:settled",event_type=POSITION_SETTLED,payload=r)
    with pytest.raises(ValueError): store.sync(read_events(orphan))

def test_hub(tmp_path):
    class Missing(Exception): pass
    class Api:
        private=True
        uploaded=[]
        def repo_info(self,*a,**kw): return SimpleNamespace(private=self.private,sha="abc")
        def upload_file(self,**kw): self.uploaded.append(kw)
    api=Api()
    def missing(*a,**kw): raise Missing()
    path=tmp_path/"ledger"
    hub=storage.HubLedger(api,missing,Missing)
    hub.load(path)
    hub.save(path)
    assert not api.uploaded
    append_event(path,event_id="x:open",event_type=POSITION_OPENED,payload=payload(),occurred_at=NOW)
    hub.save(path)
    assert api.uploaded[0]["parent_commit"]=="abc"
    clone=tmp_path/"clone"
    storage.HubLedger(api,lambda *a,**kw:path,Missing).load(clone)
    assert clone.read_bytes()==path.read_bytes()
    api.private=False
    with pytest.raises(RuntimeError): hub.load(path)

def test_production(tmp_path,monkeypatch):
    order=[]
    class Hub:
        def load(self,path): order.append("load");path.write_bytes(b"")
        def save(self,path): order.append("save")
    class Projection:
        def sync(self,events): order.append("sync")
        def diagnostic(self,operation,status,code,report): order.append(status)
    def daily(*a): return {"errors":[]}
    def settle(*a): return {"errors":["source"]}
    path=tmp_path/"ledger"
    assert storage.production("daily",NOW,daily,settle,lambda p:{},Hub(),Projection(),path)==0
    assert order==["load","save","sync","SUCCESS"]
    assert storage.production("settlement",NOW,daily,settle,lambda p:{},Hub(),Projection(),path)==4
    def fail(*a): raise ValueError("private")
    with pytest.raises(ValueError): storage.production("daily",NOW,fail,settle,lambda p:{},Hub(),Projection(),path)
    assert order[-1]=="FAILED"
    monkeypatch.setattr(storage,"run_production",lambda *a:0)
    monkeypatch.setattr("sys.argv",["machine","daily","--production"])
    assert runtime.main()==0
    monkeypatch.setattr("sys.argv",["machine","daily"])
    with pytest.raises(SystemExit): runtime.main()


def test_private_dataset_bootstrap(tmp_path,monkeypatch):
    class MissingRepo(Exception): pass
    class MissingEntry(Exception): pass
    class Api:
        created=False
        def repo_info(self,*a,**kw):
            if not self.created: raise MissingRepo()
            return SimpleNamespace(private=True,sha="init")
        def create_repo(self,**kw):
            assert kw=={"repo_id":"strata-capital/"+storage.MACHINE,"repo_type":"dataset","private":True,"exist_ok":True}
            self.created=True
    def missing(*a,**kw): raise MissingEntry()
    monkeypatch.delenv("HF_DATASET_REPO",raising=False)
    api=Api();p=tmp_path/"ledger"
    storage.HubLedger(api,missing,MissingEntry,MissingRepo).load(p)
    assert api.created and p.read_bytes()==b""
    monkeypatch.setenv("HF_DATASET_REPO","other-owner/other-dataset")
    with pytest.raises(MissingRepo): storage.HubLedger(Api(),missing,MissingEntry,MissingRepo).load(p)

def test_production_prints_the_decision_and_its_reasons(tmp_path,capsys):
    # The Daily of 16/12/2026 exited 4 with an empty CircleCI log; the reason was only in Supabase.
    import json
    class Hub:
        def load(self,path): path.write_bytes(b"")
        def save(self,path): pass
    class Projection:
        def sync(self,events): pass
        def diagnostic(self,*a): pass
    def daily(*a):
        return {"published":3,"abstentions":["BELOW_PROBABILITY_FLOOR:x"],
                "errors":["SCHEDULE_SOURCE_FAILED:futsal:HTTP_403"]*3,
                "coverage":{"acquired":4,"eligible":4,"analysed":4,"sources":{"fpf":3},"competitions":{"c":{}}}}
    assert storage.production("daily",NOW,daily,None,lambda p:{},Hub(),Projection(),tmp_path/"l")==4
    line=json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line=={"operation":"daily","status":"DEGRADED","exit_code":4,"published":3,"abstentions":1,
                  "errors":["SCHEDULE_SOURCE_FAILED:futsal:HTTP_403"],
                  "coverage":{"acquired":4,"eligible":4,"analysed":4,"sources":{"fpf":3}}}
