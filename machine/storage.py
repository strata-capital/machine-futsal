"""Private durable ledger with Hub CAS and allow-listed Supabase projection."""
from pathlib import Path
import os
import json
from urllib.request import Request,urlopen
from urllib.parse import quote
from .config import MACHINE
from .strata_ledger import read_events,opened_positions,settled_positions

LEDGER="ledger/publication_events.jsonl"

def prediction_row(p):
    over=p["market"]=="GAME_TOTAL_OVER"
    subject=None if over else p["home_team"] if p["selection"]==p["home_id"] else p["away_team"]
    return {"prediction_id":p["position_id"],"machine":MACHINE,"sport":MACHINE.removeprefix("machine-"),
            "competition":p["competition"],"event_id":p["event_id"],"event_at":p["event_at"],
            "home_team":p["home_team"],"away_team":p["away_team"],"subject_team":subject,
            "market":p["market"],"selection":f"OVER {p['line']}" if over else f"{subject} to win",
            "line":p["line"],"probability":p["probability"],"odds":None,"ev":None,
            "expected_stat":p.get("expected"),"model_version":p["model"],
            "generated_at":p["generated_at"],"published_at":p["generated_at"],"status":"PUBLISHED",
            "metadata":{k:p[k] for k in ("variant","scope","market_scope","provider_id","home_id","away_id")}}

def outcome_row(r):
    return {"prediction_id":r["position_id"],"actual_value":r.get("actual_value"),
            "won":r["won"],"settled_at":r["settled_at"],
            "metadata":{k:r[k] for k in ("winner_id","void","void_reason","result_source") if k in r}}

class Projection:
    def __init__(self):
        self.base=os.environ.get("SUPABASE_URL","").rstrip("/")
        self.key=next((os.environ[k] for k in ("SUPABASE_SECRET_KEY","SUPABASE_SERVICE_ROLE_KEY","SUPABASE_KEY") if os.environ.get(k)),None)
        if not self.base or not self.key:
            raise RuntimeError("SUPABASE_RUNTIME_MISSING")
    def send(self,table,rows,key):
        for start in range(0,len(rows),200):
            headers={"apikey":self.key,"Content-Type":"application/json","Prefer":"resolution=merge-duplicates,return=minimal"}
            if self.key.startswith("eyJ"):
                headers["Authorization"]="Bearer "+self.key
            request=Request(f"{self.base}/rest/v1/{table}?on_conflict={quote(key)}",
                            data=json.dumps(rows[start:start+200],allow_nan=False).encode(),headers=headers,method="POST")
            with urlopen(request,timeout=10) as response:
                if not 200<=response.status<300:
                    raise RuntimeError("PROJECTION_HTTP_FAILURE")
    def parameter_api(self,route,data=None):
        headers={"apikey":self.key,"Content-Type":"application/json"}
        if self.key.startswith("eyJ"):
            headers["Authorization"]="Bearer "+self.key
        request=Request(f"{self.base}/rest/v1/{route}",headers=headers,data=None if data is None else json.dumps(data,allow_nan=False).encode(),method="GET" if data is None else "POST")
        with urlopen(request,timeout=10) as response:
            return json.loads(response.read())
    def sync(self,events):
        opened=opened_positions(events)
        settled=settled_positions(events)
        if set(settled)-set(opened):
            raise ValueError("ORPHAN_OUTCOME")
        self.send("predictions",[prediction_row(p) for p in opened.values()],"prediction_id")
        self.send("outcomes",[outcome_row(r) for r in settled.values()],"prediction_id")
    def diagnostic(self,operation,status,exit_code,report):
        workflow=os.environ.get("CIRCLE_WORKFLOW_ID")
        job=os.environ.get("CIRCLE_BUILD_NUM")
        commit=os.environ.get("CIRCLE_SHA1")
        self.send("runtime_diagnostics",[{"run_key":f"{MACHINE}:{workflow or commit or 'local'}:{job or '0'}:{operation}",
                   "machine":MACHINE,"operation":operation,"status":status,"exit_code":exit_code,
                   "commit_sha":commit,"workflow_id":workflow,"job_number":job,"payload":report}],"run_key")

class HubLedger:
    def __init__(self,api,download,missing,missing_repo=None):
        self.api=api
        self.download=download
        self.missing=missing
        self.missing_repo=missing_repo
        self.repo=os.environ.get("HF_DATASET_REPO","strata-capital/"+MACHINE)
    def load(self,path):
        try:
            info=self.api.repo_info(self.repo,repo_type="dataset")
        except Exception as exc:
            # Provision only the exact machine-owned dataset, using the existing runtime token.
            if self.missing_repo is None or not isinstance(exc,self.missing_repo) or self.repo!="strata-capital/"+MACHINE:
                raise
            self.api.create_repo(repo_id=self.repo,repo_type="dataset",private=True,exist_ok=True)
            info=self.api.repo_info(self.repo,repo_type="dataset")
        if not info.private or not info.sha:
            raise RuntimeError("PRIVATE_DATASET_REQUIRED")
        self.parent=info.sha
        try:
            path.write_bytes(Path(self.download(self.repo,LEDGER,repo_type="dataset",revision=self.parent)).read_bytes())
        except self.missing as exc:
            # In Hub 0.x, local/cache/network failures subclass EntryNotFoundError.
            from huggingface_hub.errors import LocalEntryNotFoundError
            if isinstance(exc, LocalEntryNotFoundError):
                raise
            path.write_bytes(b"")
        self.original=path.read_bytes()
        read_events(path)
    def save(self,path):
        read_events(path)
        if path.read_bytes()!=self.original:
            self.api.upload_file(path_or_fileobj=str(path),path_in_repo=LEDGER,repo_id=self.repo,
                                 repo_type="dataset",parent_commit=self.parent,commit_message="Append observed machine events")

def summary(operation,status,code,report):
    """The decision and its reasons for the CircleCI log; the full report goes to Supabase."""
    out={"operation":operation,"status":status,"exit_code":code}
    for key in ("published","settled","research_recorded","research_settled"):
        if key in report:
            out[key]=report[key]
    if "abstentions" in report:
        out["abstentions"]=len(report["abstentions"])
    if "errors" in report:
        out["errors"]=list(dict.fromkeys(report["errors"]))[:50]
    coverage=report.get("coverage")
    if isinstance(coverage,dict):
        out["coverage"]={k:coverage[k] for k in ("acquired","eligible","analysed","already_published",
                                                 "outside_window_or_status","sources") if k in coverage}
    return out

def production(operation,now,daily,settle,scoreboard,hub,projection,path,parameter_cycle=None):
    try:
        hub.load(path)
        if parameter_cycle is not None:
            strength,evidence=parameter_cycle(projection,read_events(path),now)
            projection.diagnostic("parameter_test","SUCCESS",0,evidence)
            report=daily(path,now,parameters=strength) if operation=="daily" else settle(path,now)
        else:
            report=(daily if operation=="daily" else settle)(path,now)
        hub.save(path)
        projection.sync(read_events(path))
        report["scoreboard"]=scoreboard(path)
        code=4 if report["errors"] else 0
        status="DEGRADED" if code else "SUCCESS"
        print(json.dumps(summary(operation,status,code,report),ensure_ascii=False,default=str),flush=True)
        projection.diagnostic(operation,status,code,report)
        return code
    except Exception as exc:
        print(json.dumps({"operation":operation,"status":"FAILED","error_type":type(exc).__name__}),flush=True)
        projection.diagnostic(operation,"FAILED",1,{"error_type":type(exc).__name__})
        raise

def run_production(operation,now,daily,settle,scoreboard):
    from tempfile import TemporaryDirectory
    from .evolution import parameter_cycle
    from huggingface_hub import HfApi,hf_hub_download
    from huggingface_hub.errors import EntryNotFoundError,RepositoryNotFoundError
    token=os.environ["HF_TOKEN"]
    api=HfApi(token=token)
    def download(*args,**kwargs):
        return hf_hub_download(*args,token=token,**kwargs)
    with TemporaryDirectory() as folder:
        return production(operation,now,daily,settle,scoreboard,
                          HubLedger(api,download,EntryNotFoundError,RepositoryNotFoundError),Projection(),Path(folder)/"ledger",parameter_cycle)
