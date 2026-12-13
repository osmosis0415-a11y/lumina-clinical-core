"""Optional offline synthetic line recognition comparison. Linux CPU only.
No runtime downloads, remote code, real patient data or clinical authorization.
Recommended checkpoint: microsoft/trocr-base-handwritten (safetensors).
Run: python -m dsa.trocr_comparison --model-dir /approved/local/model
"""
import argparse
import importlib.util
import hashlib
import io
import json
import os
from pathlib import Path
import re
import resource
import statistics
import subprocess
import sys
import time
from PIL import Image
from dsa.local_ocr_benchmark import LINES, fixture, recognize, distance

NUMBERS = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
def numeric_tokens(text):
    return NUMBERS.findall(text)

def score(rows):
    if not rows:
        raise ValueError("No measured rows")
    numeric = [r for r in rows if numeric_tokens(r["reference"]) or numeric_tokens(r["prediction"])]
    latencies = [r["seconds"] for r in rows]
    return {"lines":len(rows),"exact":sum(r["reference"]==r["prediction"] for r in rows),
            "cer":sum(distance(r["reference"],r["prediction"]) for r in rows)/sum(len(r["reference"]) for r in rows),
            "wer":sum(distance(r["reference"].split(),r["prediction"].split()) for r in rows)/sum(len(r["reference"].split()) for r in rows),
            "numeric_lines":len(numeric),
            "numeric_error_lines":sum(numeric_tokens(r["reference"])!=numeric_tokens(r["prediction"]) for r in numeric),
            "numeric_errors":[{"reference":r["reference"],"prediction":r["prediction"]}
                              for r in numeric if numeric_tokens(r["reference"])!=numeric_tokens(r["prediction"])],
            "recognition_seconds":sum(latencies),"median_line_seconds":statistics.median(latencies),
            "max_line_seconds":max(latencies)}

def _file_hash(path):
    h=hashlib.sha256()
    with path.open("rb") as fp:
        for block in iter(lambda:fp.read(1024*1024),b""):h.update(block)
    return h.hexdigest()

def manifest(directory):
    """Accept only a locally provisioned safetensors checkpoint, never a pickle."""
    directory=Path(directory).expanduser().resolve()
    if not directory.is_dir(): raise FileNotFoundError("LOCAL_MODEL_DIRECTORY_MISSING")
    weights=directory/"model.safetensors"
    if not weights.is_file():raise FileNotFoundError("LOCAL_SAFETENSORS_MISSING")
    files=sorted(p for p in directory.iterdir() if p.is_file() and
                 p.suffix in (".json",".txt",".model",".safetensors"))
    if len(files)>64 or sum(p.stat().st_size for p in files)>2*1024**3:
        raise ValueError("LOCAL_MODEL_SIZE_LIMIT")
    if any(p.is_symlink() for p in files):raise ValueError("LOCAL_MODEL_SYMLINK")
    return {p.name:_file_hash(p) for p in files}

class LocalTrOCR:
    def __init__(self,directory):
        directory=Path(directory).expanduser().resolve()
        self.files=manifest(directory)
        os.environ["HF_HUB_OFFLINE"]="1"
        os.environ["TRANSFORMERS_OFFLINE"]="1"
        import torch
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel
        self.torch=torch
        torch.set_num_threads(1)
        self.processor=TrOCRProcessor.from_pretrained(str(directory),local_files_only=True,trust_remote_code=False)
        self.model=VisionEncoderDecoderModel.from_pretrained(str(directory),local_files_only=True,
                trust_remote_code=False,use_safetensors=True).to("cpu").eval()

    def __call__(self,raw):
        if not isinstance(raw,bytes) or not raw or len(raw)>2*1024*1024:
            raise ValueError("INVALID_OCR_BYTES")
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!="PNG" or im.width*im.height>2_000_000 or getattr(im,"n_frames",1)!=1:
                raise ValueError("INVALID_OCR_IMAGE")
            image=im.convert("RGB")
        with self.torch.inference_mode():
            pixels=self.processor(images=image,return_tensors="pt").pixel_values
            ids=self.model.generate(pixels,max_new_tokens=128,num_beams=1,do_sample=False)
            if ids.shape[-1]>=129:
                raise ValueError("TRUNCATED_RECOGNITION")
            text=self.processor.batch_decode(ids,skip_special_tokens=True)[0].strip()
        if len(text)>4000:raise ValueError("OCR_OUTPUT_LIMIT")
        return text

def worker(engine, directory=None):
    started=time.perf_counter()
    if engine=="tesseract":
        fn=recognize
        identity={"version":subprocess.check_output(["tesseract","--version"],text=True).splitlines()[0]}
    elif engine=="trocr":
        if directory is None:raise ValueError("LOCAL_MODEL_REQUIRED")
        fn=LocalTrOCR(directory)
        import transformers
        identity={"torch":fn.torch.__version__,"transformers":transformers.__version__,"model_files_sha256":fn.files}
    else:raise ValueError("INVALID_ENGINE")
    setup=time.perf_counter()-started
    rows=[]
    for degraded in (False,True):
        for i,ref in enumerate(LINES):
            raw=fixture(ref,100+i,degraded)
            start=time.perf_counter()
            pred=fn(raw)
            rows.append({"degraded":degraded,"reference":ref,"prediction":pred,
                "sha256":hashlib.sha256(raw).hexdigest(),"seconds":time.perf_counter()-start})
    # Linux ru_maxrss is KiB. Child max is largest individual child, not aggregate.
    return {"engine":engine,"identity":identity,"setup_seconds":setup,"rows":rows,
            "peak_worker_rss_kib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "peak_child_rss_kib":resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
            "overall":score(rows),"clean":score(rows[:len(LINES)]),"degraded":score(rows[len(LINES):])}

def same_fixtures(a,b):
    return [(r["sha256"],r["reference"],r["degraded"]) for r in a["rows"]]==[
            (r["sha256"],r["reference"],r["degraded"]) for r in b["rows"]]

def compare(directory=None):
    results={}
    for engine in ("tesseract","trocr"):
        if engine=="trocr" and directory is None:
            results[engine]={"status":"NOT_RUN","reason":"LOCAL_MODEL_REQUIRED"}
            continue
        if engine=="trocr":
            if not (Path(directory).expanduser()/"model.safetensors").is_file():
                results[engine]={"status":"NOT_RUN","reason":"LOCAL_SAFETENSORS_MISSING"}
                continue
            if any(importlib.util.find_spec(x) is None for x in ("torch","transformers")):
                results[engine]={"status":"NOT_RUN","reason":"LOCAL_DEPENDENCIES_MISSING"}
                continue
        args=[sys.executable,"-m","dsa.trocr_comparison","--worker",engine]
        if engine=="trocr":args+=["--model-dir",str(directory)]
        try:
            p=subprocess.run(args,capture_output=True,text=True,check=True,timeout=240,
                env={**os.environ,"OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1","HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"})
            results[engine]={"status":"MEASURED",**json.loads(p.stdout)}
        except (subprocess.SubprocessError,OSError,ValueError) as exc:
            results[engine]={"status":"NOT_RUN","reason":type(exc).__name__}
    both=all(results[e]["status"]=="MEASURED" for e in results)
    if both and not same_fixtures(results["tesseract"],results["trocr"]):
        raise ValueError("BENCHMARK_FIXTURE_MISMATCH")
    return {"measurement":"SYNTHETIC_LINE_RECOGNITION_ONLY","matched_comparison":both,
            "results":results,"clinical_release_allowed":False,"real_handwriting_accuracy":None}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model-dir")
    p.add_argument("--worker",choices=("tesseract","trocr"))
    args=p.parse_args()
    print(json.dumps(worker(args.worker,args.model_dir) if args.worker else compare(args.model_dir),indent=2))

if __name__=="__main__":main()
