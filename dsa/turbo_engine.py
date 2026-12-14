"""Experimental Turbo layer; synthetic-only. No default activation or external service.
One warm CPU model per process, serialized generation, bounded concurrent
source preprocessing, no disk cache or cross-encounter reuse.
"""
import copy
import hashlib
import json
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contracts.ai_gateway_v1 import validate_result
from dsa.ai_gateway import NotDispatched
from dsa.document_vision_models import OfflineModel,MODELS
from dsa.florence_clinical import MODEL_ID,MODEL_REVISION,FlorenceTransport,emit_progress
from dsa.multimodal_extraction import MultimodalAdapter,validate_source,PROMPT
from dsa.hybrid_recognition import plan_recognition,preview_local_page

PIPELINE_REVISION="turbo-florence-v1"

class TurboAdapter(MultimodalAdapter):
    """Use ONLY as a server-owned AIGateway provider. Gateway authorizes and
    reserves every job, including cache hits; tokens are conservatively charged
    as original generation. Cache contains UNVERIFIED extraction, not facts.
    """
    def __init__(self,recognizer,*,fingerprint,concurrent_jobs=2,cache_entries=16,ttl_seconds=120,cache_bytes=2*1024**2,clock=time.monotonic):
        if not callable(recognizer) or not isinstance(fingerprint,str) or not fingerprint:raise ValueError("INVALID_MODEL")
        for val,lo,hi in ((concurrent_jobs,1,4),(cache_entries,0,64),(ttl_seconds,1,300),(cache_bytes,0,4*1024**2)):
            if type(val) is not int or not lo<=val<=hi:raise ValueError("INVALID_TURBO_LIMIT")
        self._model_lock=threading.Lock()
        def serialized(raw,cap):
            with self._model_lock:
                return recognizer(raw,cap)
        super().__init__(FlorenceTransport(serialized))
        self._slots=threading.BoundedSemaphore(concurrent_jobs)
        self._lock=threading.Lock();self._cache=OrderedDict();self._pending=set()
        self._bytes=0;self._entries=cache_entries;self._max_bytes=cache_bytes;self._ttl=ttl_seconds
        self._clock=clock;self._fingerprint=fingerprint;self._epoch=0
        self._hits=0;self._misses=0

    @classmethod
    def from_local_model(cls,directory,*,cpu_threads=1,**kwargs):
        model=OfflineModel("florence",directory,cpu_threads=cpu_threads)
        fp=hashlib.sha256(json.dumps({"files":model.files,"versions":model.versions,
            "threads":cpu_threads,"revision":MODEL_REVISION,"pipeline":PIPELINE_REVISION},sort_keys=True).encode()).hexdigest()
        obj=cls(model.recognize_counted,fingerprint=fp,**kwargs)
        obj.model_metadata={"files":model.files,"versions":model.versions,"cpu_threads":cpu_threads,"fingerprint":fp}
        return obj

    def _key(self,request,source,model):
        return (request.scope.institution,request.scope.encounter,source.sha256,source.media_type,
            tuple((p.derivative_sha256,p.width,p.height,p.orientation) for p in source.pages),
            request.max_tokens,model,self._fingerprint,PIPELINE_REVISION,hashlib.sha256(PROMPT.encode()).hexdigest())

    def _drop(self,key):
        _,_,size=self._cache.pop(key);self._bytes-=size

    def _purge(self,now):
        for key,(expiry,_,_) in list(self._cache.items()):
            if expiry<=now:self._drop(key)

    def clear(self):
        # Inflight results from the previous epoch will not repopulate cache.
        with self._lock:
            self._cache.clear();self._bytes=0;self._epoch+=1

    def stats(self):
        with self._lock:
            self._purge(self._clock())
            return {"hits":self._hits,"misses":self._misses,"entries":len(self._cache),"bytes":self._bytes}

    def __call__(self,request,model,source):
        if model!=MODEL_ID:raise ValueError("FLORENCE_MODEL_MISMATCH")
        validate_source(source,request.scope,request.source_sha256,request.pages,
            "pdf" if source.media_type=="application/pdf" else "image")
        key=self._key(request,source,model)
        with self._lock:
            self._purge(self._clock())
            if key in self._cache:
                _,result,_=self._cache[key];self._cache.move_to_end(key);self._hits+=1
                out=copy.deepcopy(result);out["job_id"]=request.job_id
                checked=validate_result(request,out,authorized_scope=request.scope,approved_model=model)
                for p in source.pages:emit_progress(p.number,"CACHED")
                return checked
            if key in self._pending or not self._slots.acquire(blocking=False):
                # No model invocation: existing gateway retry state machine handles backpressure.
                raise NotDispatched()
            self._pending.add(key);epoch=self._epoch;self._misses+=1
        try:
            out=super().__call__(request,model,source)
            if out["state"]=="COMPLETED":
                size=len(json.dumps(out,allow_nan=False,separators=(",",":")).encode())
                with self._lock:
                    if epoch==self._epoch and self._entries and size<=self._max_bytes:
                        self._purge(self._clock())
                        while self._cache and (len(self._cache)>=self._entries or self._bytes+size>self._max_bytes):
                            self._drop(next(iter(self._cache)))
                        self._cache[key]=(self._clock()+self._ttl,copy.deepcopy(out),size);self._bytes+=size
            return out
        finally:
            with self._lock:
                self._pending.remove(key);self._slots.release()

def turbo_plan(principal,record,registry,source,page_kinds):
    """Preserve explicit classification and all approval gates. No auto fallback."""
    return plan_recognition(principal,record,registry,source,page_kinds)

def parallel_previews(principal,record,registry,source,page_kinds,*,workers=2,attest_quality_review=False):
    """Only explicit native/printed local previews. Results remain unverified.
    Bounded parallel child processes; no automatic vision invocation.
    """
    if type(workers) is not int or not 1<=workers<=4:raise ValueError("INVALID_WORKERS")
    plan=turbo_plan(principal,record,registry,source,page_kinds)
    eligible=[p for p in plan["pages"] if p["kind"] in ("NATIVE_PDF","PRINTED") and
        (p["state"]=="LOCAL_PREVIEW_AVAILABLE" or attest_quality_review is True)]
    def one(p):
        return preview_local_page(principal,record,registry,source,page=p["page"],kind=p["kind"],
            attest_quality_review=attest_quality_review)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        previews=list(pool.map(one,eligible))
    # Reauthorize after asynchronous work before returning any preview.
    turbo_plan(principal,record,registry,source,page_kinds)
    return {"plan":plan,"previews":previews,"automatic_dispatch":False,"final_export_allowed":False}
