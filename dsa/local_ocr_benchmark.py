"""Offline synthetic stroke-text OCR benchmark. Never a clinical authorization."""
import hashlib
import io
import json
import os
import random
import subprocess
import time
from PIL import Image, ImageDraw, ImageFilter

# Original synthetic pen-stroke templates, not a real handwriting corpus.
GLYPHS={
'A':[(0,9,3,0,6,9),(1,6,5,6)],'B':[(0,9,0,0,4,0,6,2,4,4,0,4,4,4,6,7,4,9,0,9)],
'C':[(6,1,2,0,0,3,0,7,2,9,6,8)],'D':[(0,9,0,0,3,0,6,3,6,6,3,9,0,9)],
'E':[(6,0,0,0,0,9,6,9),(0,4,5,4)],'F':[(0,9,0,0,6,0),(0,4,5,4)],'G':[(6,1,2,0,0,3,0,7,2,9,6,8,6,5,3,5)],
'H':[(0,0,0,9),(6,0,6,9),(0,4,6,4)],'I':[(0,0,6,0),(3,0,3,9),(0,9,6,9)],
'K':[(0,0,0,9),(6,0,0,5,6,9)],'L':[(0,0,0,9,6,9)],'M':[(0,9,0,0,3,5,6,0,6,9)],
'N':[(0,9,0,0,6,9,6,0)],'O':[(3,0,0,2,0,7,3,9,6,7,6,2,3,0)],
'P':[(0,9,0,0,4,0,6,2,4,4,0,4)],'R':[(0,9,0,0,4,0,6,2,4,4,0,4),(3,4,6,9)],
'S':[(6,1,2,0,0,2,2,4,5,5,6,7,4,9,0,8)],'T':[(0,0,6,0),(3,0,3,9)],
'U':[(0,0,0,7,2,9,4,9,6,7,6,0)],'V':[(0,0,3,9,6,0)],'W':[(0,0,1,9,3,4,5,9,6,0)],
'0':[(3,0,0,2,0,7,3,9,6,7,6,2,3,0)],'1':[(1,2,3,0,3,9),(1,9,5,9)],
'2':[(0,2,2,0,5,0,6,2,5,4,0,9,6,9)],'3':[(0,0,6,0,3,4,6,5,6,7,4,9,0,8)],
'4':[(4,0,0,6,6,6),(4,0,4,9)],'5':[(6,0,0,0,0,4,4,4,6,6,4,9,0,8)],
'6':[(6,0,2,1,0,4,0,7,2,9,5,9,6,6,4,4,0,4)],'7':[(0,0,6,0,2,9)],
'8':[(3,0,0,2,3,4,6,2,3,0),(3,4,0,6,0,8,3,9,6,8,6,6,3,4)],
'9':[(6,5,2,5,0,3,2,0,5,0,6,3,6,7,2,9)],'.':[(3,9,3.2,9)],
'/':[(6,0,0,9)],'-':[(0,5,6,5)],':':[(3,3,3.2,3),(3,7,3.2,7)]}
LINES=('HB 9.4 G/DL','WBC 8200','CRP 12 MG/L','K 3.8 MMOL/L','BP 120/80','NO FEVER','DATE 05/06/2026','DOSE 0.5 MG')

def fixture(text, seed, degraded=False):
    rng=random.Random(seed)
    im=Image.new('L',(len(text)*48+60,125),245 if degraded else 255)
    d=ImageDraw.Draw(im); x=30
    for ch in text:
        if ch==' ': x+=35; continue
        dy=rng.uniform(-5,5); slant=rng.uniform(-.9,1.2)
        for stroke in GLYPHS[ch]:
            pts=[(round(x+stroke[i]*5+slant*stroke[i+1]+rng.uniform(-1,1)),round(30+stroke[i+1]*6+dy+rng.uniform(-1,1))) for i in range(0,len(stroke),2)]
            d.line(pts,fill=45 if degraded else 0,width=rng.randint(3,5),joint='curve')
        x+=rng.randint(43,48)
    if degraded:
        im=im.rotate(3,resample=Image.Resampling.BICUBIC,fillcolor=245).filter(ImageFilter.GaussianBlur(1.4))
    b=io.BytesIO(); im.save(b,format='PNG'); return b.getvalue()

def recognize(raw):
    """One bounded PNG line, actual local LSTM inference, no reference input."""
    if not isinstance(raw,bytes) or not raw or len(raw)>2*1024*1024: raise ValueError('invalid OCR bytes')
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!='PNG' or im.width*im.height>2_000_000 or getattr(im,'n_frames',1)!=1: raise ValueError('invalid OCR image')
        im.verify()
    p=subprocess.run(['tesseract','stdin','stdout','-l','eng','--oem','1','--psm','7'],input=raw,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=15,env={**os.environ,'OMP_THREAD_LIMIT':'1'})
    if len(p.stdout)>16384: raise ValueError('OCR output limit')
    return p.stdout.decode('utf-8').strip()

def distance(a,b):
    p=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        c=[i]
        for j,y in enumerate(b,1): c.append(min(c[-1]+1,p[j]+1,p[j-1]+(x!=y)))
        p=c
    return p[-1]

def run():
    rows=[]
    for degraded in (False,True):
        for i,ref in enumerate(LINES):
            raw=fixture(ref,100+i,degraded)
            t=time.perf_counter(); pred=recognize(raw); elapsed=time.perf_counter()-t
            rows.append(dict(degraded=degraded,reference=ref,prediction=pred,sha256=hashlib.sha256(raw).hexdigest(),seconds=round(elapsed,4)))
    def score(items):
        return dict(lines=len(items),exact=sum(r['reference']==r['prediction'] for r in items),cer=sum(distance(r['reference'],r['prediction']) for r in items)/sum(len(r['reference']) for r in items),wer=sum(distance(r['reference'].split(),r['prediction'].split()) for r in items)/sum(len(r['reference'].split()) for r in items),seconds=round(sum(r['seconds'] for r in items),4))
    return dict(engine=subprocess.check_output(['tesseract','--version'],text=True).splitlines()[0],clean=score(rows[:len(LINES)]),degraded=score(rows[len(LINES):]),overall=score(rows),rows=rows,clinical_release_allowed=False,real_handwriting_accuracy=None)

if __name__=='__main__': print(json.dumps(run(),indent=2))
