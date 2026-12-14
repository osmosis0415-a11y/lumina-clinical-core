"""Synthetic-only process-local coordinator, not a durable job queue.
Synchronous execute() is called by a server worker; poll() exposes metadata
while it runs. Never publishes partial OCR or stores clinical text/source bytes.
Every execution/resume and poll requires a currently authorized principal.
"""
import hashlib
import json
import threading
import time
from collections import OrderedDict
from contracts.ai_gateway_v1 import AIRequest,Scope
from dsa.access_control import require
from dsa.ai_gateway import QuotaExceeded
from dsa.florence_clinical import PAGE_PROGRESS,MODEL_ID,MODEL_REVISION
from dsa.multimodal_extraction import validate_source
from dsa.turbo_engine import TurboAdapter

RETRYABLE=frozenset({"BUSY","RETRY_PENDING","UNAVAILABLE"})
TERMINAL=frozenset({"COMPLETED","ABSTAINED","UNKNOWN","RECOVERY_REQUIRED","CANCELLED","DENIED","FAILED"})

class TurboCoordinator:
    def __init__(self,gateway,*,max_active=2,per_resident=1,max_records=64,ttl_seconds=300,clock=time.monotonic):
        if not isinstance(gateway.provider,TurboAdapter) or gateway.config.synthetic_only is not True:
            raise ValueError("SYNTHETIC_TURBO_GATEWAY_REQUIRED")
        for v,lo,hi in ((max_active,1,4),(per_resident,1,max_active),(max_records,max_active,128),(ttl_seconds,1,900)):
            if type(v) is not int or not lo<=v<=hi:raise ValueError("COORDINATOR_LIMIT")
        self.gateway=gateway;self.registry=gateway.registry
        self._max=max_active;self._per=per_resident;self._records=max_records
        self._ttl=ttl_seconds;self._clock=clock;self._lock=threading.Lock()
        self._jobs=OrderedDict();self._active=0;self._users={}

    def _purge(self):
        now=self._clock()
        for k,j in list(self._jobs.items()):
            if j["state"]!="RUNNING" and j["expires"]<=now:self._jobs.pop(k)

    def _public(self,j):
        return {"job_id":j["job_id"],"state":j["state"],"pages":dict(j["pages"]),
                "completed_pages":sum(x in ("COMPLETED","CACHED") for x in j["pages"].values()),
                "processed_pages":sum(x in ("COMPLETED","CACHED","ABSTAINED","FAILED") for x in j["pages"].values()),
                "total_pages":len(j["pages"]),"attempts":j["attempts"],
                "retry_allowed":j["state"] in RETRYABLE,"promotion_allowed":False,"final_export_allowed":False}

    def poll(self,principal,record,job_id):
        require(principal,"ai_request",record,self.registry)
        with self._lock:
            self._purge();j=self._jobs.get((record.institution,job_id))
            if j is None or j["owner"]!=(principal.user_id,record.encounter):raise LookupError("JOB_NOT_FOUND")
            return self._public(j)

    def execute(self,principal,record,source,*,job_id,idempotency_key,max_tokens,route="local"):
        require(principal,"ai_request",record,self.registry)
        media="pdf" if source.media_type=="application/pdf" else "image"
        req=AIRequest(Scope(record.institution,record.encounter),job_id,source.sha256,len(source.pages),max_tokens,idempotency_key)
        validate_source(source,req.scope,req.source_sha256,req.pages,media)
        # The coordinator does not approve a route. It also refuses mismatched
        # model provenance or nonzero rates for this local experiment.
        config=self.gateway.config.route(route)
        if (config.provider,config.model,config.revision,config.per_page,config.per_1k_tokens)!=("local",MODEL_ID,MODEL_REVISION,0,0):
            raise PermissionError("LOCAL_TURBO_ROUTE_REQUIRED")
        digest=hashlib.sha256(json.dumps([source.sha256,media,max_tokens,idempotency_key,route,
            [(p.derivative_sha256,p.width,p.height,p.orientation) for p in source.pages]],separators=(",",":")).encode()).hexdigest()
        key=(record.institution,job_id);owner=(principal.user_id,record.encounter);user=(record.institution,principal.user_id)
        with self._lock:
            self._purge();j=self._jobs.get(key)
            if j is not None:
                if j["owner"]!=owner:raise LookupError("JOB_NOT_FOUND")
                if j["digest"]!=digest:raise ValueError("JOB_BINDING_MISMATCH")
                if j["state"] not in RETRYABLE:return {"progress":self._public(j),"result":None}
            if self._active>=self._max or self._users.get(user,0)>=self._per:
                # No gateway reservation or inference for a busy request.
                return {"progress":{"job_id":job_id,"state":"BUSY","retry_allowed":True,
                    "promotion_allowed":False,"final_export_allowed":False},"result":None}
            if j is None:
                if len(self._jobs)>=self._records:raise RuntimeError("PROGRESS_CAPACITY")
                j={"job_id":job_id,"owner":owner,"digest":digest,"attempts":0,"pages":{}}
                self._jobs[key]=j
            j.update(state="RUNNING",pages={p.number:"QUEUED" for p in source.pages},expires=self._clock()+self._ttl)
            j["attempts"]+=1;self._active+=1;self._users[user]=self._users.get(user,0)+1

        def observe(page,state):
            # Internal callback; no user code and no sensitive content.
            with self._lock:
                if page in j["pages"] and state in ("PROCESSING","COMPLETED","ABSTAINED","FAILED","CACHED"):
                    j["pages"][page]=state
        token=PAGE_PROGRESS.set(observe);result=None;state="FAILED"
        try:
            out=self.gateway.extract(principal,record,job_id=job_id,idempotency_key=idempotency_key,
                source_sha256=source.sha256,pages=len(source.pages),max_tokens=max_tokens,route=route,media=media,source=source)
            state=out["state"]
            if out.get("replay") and out.get("result") is None and state not in ("CANCELLED",):
                state="RECOVERY_REQUIRED"
            elif state in ("COMPLETED","ABSTAINED") and out.get("result") is not None:
                result=out
            elif state not in RETRYABLE|TERMINAL:
                state="RECOVERY_REQUIRED"
            # Authorization may have changed while the worker was busy.
            require(principal,"ai_request",record,self.registry)
        except (QuotaExceeded,PermissionError):
            state="DENIED";result=None
        except Exception:
            # If dispatch may have happened, no blind retry; gateway ledger
            # remains the durable authority on reservations/settlement.
            state="RECOVERY_REQUIRED";result=None
        finally:
            PAGE_PROGRESS.reset(token)
            with self._lock:
                j.update(state=state,expires=self._clock()+self._ttl)
                self._active-=1;self._users[user]-=1
                if self._users[user]==0:del self._users[user]
                progress=self._public(j)
        require(principal,"ai_request",record,self.registry)
        return {"progress":progress,"result":result}
