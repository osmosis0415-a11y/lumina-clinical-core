"""Research-only supervised adaptation on newly generated fictional pages.
No actual patient records, external inference, live route or automatic adoption.
"""
import argparse
import hashlib
import io
import math
import re
import time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from dsa.document_vision_models import OfflineModel,MODELS
from dsa.document_vision_benchmark import evaluate,aggregate,_box_valid
from dsa.florence_clinical import FlorenceTransport,MODEL_ID,prepare_pixels
from dsa.numeric_integrity import spatial_numeric_errors
from dsa.handwriting_evaluation import _write

# Small engineering experiment. Different content across splits; generated
# glyphs do NOT establish writer independence or authentic handwriting accuracy.
TRAIN=(
 ("train-1",("DATE 03/06/2026","Hb 10.7 g/dL","CRP negative")),
 ("train-2",("POD 2","BP 112/72","No fever")),
 ("train-3",("LMP 4/6","FHR 142 bpm","NAD")),
 ("train-4",("Referral requested","K 3.8 mmol/L","Dose held")),
)
EVAL=(
 ("eval-1",("DATE 09/06/2026","Hb 8.3 g/dL","CRP positive")),
 ("eval-2",("POD 4","BP 118/76","K 4.6 mmol/L")),
 ("eval-3",("FHR 136 bpm","No cough","Review with reports")),
)

def make_pages(specs):
    for idx,(ident,lines) in enumerate(specs):
        w,h=720,440;im=Image.new("RGB",(w,h),"white");d=ImageDraw.Draw(im)
        font=ImageFont.load_default(size=28);ref=[]
        for i,line in enumerate(lines):
            xy=(35+(i*7+idx*3)%20,45+i*120)
            d.text(xy,line,font=font,fill=(18,35,75))
            l,t,r,b=d.textbbox(xy,line,font=font)
            ref.append({"text":line,"bbox":[l/w,t/h,r/w,b/h]})
        buf=io.BytesIO();im.save(buf,format="PNG");raw=buf.getvalue()
        yield {"id":ident,"raw":raw,"sha256":hashlib.sha256(raw).hexdigest(),"reference":ref}

def target(rows):
    """Florence OCR-with-region target: exact text followed by 8 location tokens."""
    if not isinstance(rows,list) or not 1<=len(rows)<=40:raise ValueError("TARGET_ROWS")
    parts=[]
    for row in rows:
        text=row["text"];box=row["bbox"]
        if not isinstance(text,str) or not text.strip() or len(text)>400 or "<" in text or ">" in text or not _box_valid(box):
            raise ValueError("INVALID_TARGET")
        l,t,r,b=box
        coords=[l,t,r,t,r,b,l,b]
        parts.append(text+"".join("<loc_"+str(min(999,int(v*1000)))+">" for v in coords))
    return "".join(parts)

def separate(train,held):
    if not train or not held or len(train)>12 or len(held)>12:raise ValueError("EXPERIMENT_LIMIT")
    for key in ("id","sha256"):
        a=[r[key] for r in train];b=[r[key] for r in held]
        if len(set(a+b))!=len(a+b):raise ValueError("SPLIT_LEAKAGE")
    # Prevent exact target duplication as well as image duplication.
    if {target(r["reference"]) for r in train}&{target(r["reference"]) for r in held}:raise ValueError("REFERENCE_LEAKAGE")

def measure(model,pages):
    transport=FlorenceTransport(model.recognize_counted);out=[]
    for page in pages:
        raw=page["raw"]
        with Image.open(io.BytesIO(raw)) as im:w,h=im.size
        t=time.perf_counter()
        response=transport({"model":MODEL_ID,"max_tokens":512,"pages":[{"page":1,"bytes":raw,"sha256":page["sha256"],"width":w,"height":h}]})
        p=response["pages"][0]
        pred=[{"text":r["transcription"],"bbox":r["bbox"]} for r in p["candidates"]]
        ref=page["reference"]
        out.append({"id":page["id"],"sha256":page["sha256"],"reference":ref,"predictions":pred,"state":p["state"],
                    "metrics":evaluate(ref,pred,localization_supported=True),"numeric":spatial_numeric_errors(ref,pred),
                    "seconds":time.perf_counter()-t})
    return {"rows":out,"overall":aggregate(out),"spatial_numeric_errors":sum(r["numeric"]["error_count"] for r in out)}

def train_once(wrapper,train,*,steps=4,learning_rate=1e-5):
    # Bounded partial-parameter tuning, not LoRA and not full model fine-tuning.
    # Adapt the final decoder attention projections only; all other weights frozen.
    torch=wrapper.torch;model=wrapper.model
    if type(steps) is not int or not 1<=steps<=12 or not 0<learning_rate<=1e-4:raise ValueError("TRAINING_LIMIT")
    named=list(model.named_parameters())
    matches=[]
    for name,p in named:
        p.requires_grad_(False)
        m=re.search(r"decoder\.layers\.(\d+)\..*\.(?:q_proj|v_proj)\.weight$",name)
        if m:matches.append((int(m.group(1)),name,p))
    if not matches:raise ValueError("DECODER_PROJECTION_NOT_FOUND")
    last=max(i for i,_,_ in matches)
    selected=[(n,p) for i,n,p in matches if i==last]
    count=sum(p.numel() for _,p in selected)
    if not 0<count<=5_000_000:raise ValueError("TRAINABLE_PARAMETER_LIMIT")
    before={n:p.detach().clone() for n,p in selected}
    for _,p in selected:p.requires_grad_(True)
    opt=torch.optim.AdamW([p for _,p in selected],lr=learning_rate,weight_decay=0)
    losses=[]
    # Keep dropout disabled for reproducible small experiment; gradients enabled.
    model.eval()
    for step in range(steps):
        page=train[step%len(train)]
        pixels,_=prepare_pixels(page["raw"])
        if pixels is None:raise ValueError("EMPTY_TRAINING_PAGE")
        with Image.open(io.BytesIO(pixels)) as im:image=im.convert("RGB")
        inputs=wrapper.processor(text="<OCR_WITH_REGION>",images=image,return_tensors="pt")
        labels=wrapper.processor.tokenizer(target(page["reference"]),return_tensors="pt",add_special_tokens=True).input_ids
        if labels.shape[-1]>512:raise ValueError("TARGET_TOKEN_LIMIT")
        opt.zero_grad(set_to_none=True)
        output=model(**inputs,labels=labels,use_cache=False)
        loss=output.loss
        if loss is None or not torch.isfinite(loss).item():raise ValueError("NONFINITE_LOSS")
        loss.backward()
        norm=torch.nn.utils.clip_grad_norm_([p for _,p in selected],1.0)
        if not torch.isfinite(norm).item() or norm.item()==0:raise ValueError("INVALID_GRADIENT")
        opt.step();losses.append(float(loss.detach()))
    delta={n:(p.detach()-before[n]).contiguous().cpu() for n,p in selected}
    if not all(torch.isfinite(v).all().item() for v in delta.values()) or not any(torch.count_nonzero(v).item() for v in delta.values()):
        raise ValueError("NO_FINITE_WEIGHT_CHANGE")
    for _,p in selected:p.requires_grad_(False)
    return delta,{"steps":steps,"learning_rate":learning_rate,"trainable_parameters":count,"parameter_names":list(delta),"losses":losses}

def run(directory,report):
    root=Path(report);root.mkdir(parents=True,exist_ok=True)
    train=list(make_pages(TRAIN));held=list(make_pages(EVAL));separate(train,held)
    wrapper=OfflineModel("florence",directory,cpu_threads=2)
    baseline=measure(wrapper,held)
    _write(root/"baseline.json",baseline)
    t=time.perf_counter();delta,training=train_once(wrapper,train);training["seconds"]=time.perf_counter()-t
    candidate=measure(wrapper,held)
    # Store only a small research delta locally; never alter pinned base model.
    from safetensors.torch import save_file
    delta_path=root/"research-delta.safetensors"
    if delta_path.exists():raise FileExistsError("DELTA_EXISTS")
    save_file(delta,str(delta_path))
    result={"complete":True,"base_revision":MODELS["florence"][1],"base_weight_sha256":wrapper.files["model.safetensors"],
            "train":[{"id":r["id"],"sha256":r["sha256"]} for r in train],
            "evaluation":[{"id":r["id"],"sha256":r["sha256"]} for r in held],
            "training":training,"baseline":baseline,"candidate":candidate,
            "delta_sha256":hashlib.sha256(delta_path.read_bytes()).hexdigest(),
            "fixture_kind":"GENERATED_TEXT_ENGINEERING_EXPERIMENT","clinical_release_allowed":False,
            "B04_eligible":False,"activation_allowed":False}
    _write(root/"finetune.json",result)
    print("Updated parameters:",training["trainable_parameters"],"losses:",training["losses"])
    print("Baseline:",baseline["overall"],"spatial numeric errors:",baseline["spatial_numeric_errors"])
    print("Candidate:",candidate["overall"],"spatial numeric errors:",candidate["spatial_numeric_errors"])
    print("No automatic activation; independent handwriting validation still required.")
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("directory");p.add_argument("report");a=p.parse_args();run(a.directory,a.report)
