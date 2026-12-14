"""Experimental capture preview only. Original source and OCR route unchanged.
Coordinates are normalized on the displayed source derivative. Preview boxes
map back to an original-image polygon; they are not promotable evidence.
"""
import math
import hashlib
import io
from PIL import Image,ImageFilter,ImageChops
from contracts.ai_gateway_v1 import Scope
from dsa.access_control import require
from dsa.multimodal_extraction import validate_source
from dsa.source_ingestion import _inverse

def _cross(a,b,c):
    return (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])

def quad(points):
    if not isinstance(points,(list,tuple)) or len(points)!=4:
        raise ValueError("FOUR_CORNERS_REQUIRED")
    if any(not isinstance(p,(list,tuple)) or len(p)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in p) for p in points):
        raise ValueError("INVALID_CORNER")
    p=tuple(tuple(float(v) for v in a) for a in points)
    if min(_cross(p[i],p[(i+1)%4],p[(i+2)%4]) for i in range(4))<=.005:
        raise ValueError("NONCONVEX_OR_WRONG_ORDER")
    area=sum(p[i][0]*p[(i+1)%4][1]-p[i][1]*p[(i+1)%4][0] for i in range(4))/2
    if area<.25 or not (p[0][0]<p[1][0] and p[3][0]<p[2][0] and p[0][1]<p[3][1] and p[1][1]<p[2][1]):
        raise ValueError("PAGE_GEOMETRY_UNCERTAIN")
    return p

def _solve(matrix):
    a=[list(r) for r in matrix]
    for i in range(8):
        k=max(range(i,8),key=lambda k:abs(a[k][i]))
        if abs(a[k][i])<1e-10:raise ValueError("SINGULAR_TRANSFORM")
        a[i],a[k]=a[k],a[i]
        pivot=a[i][i];a[i]=[v/pivot for v in a[i]]
        for j in range(8):
            if j==i:continue
            factor=a[j][i];a[j]=[v-factor*w for v,w in zip(a[j],a[i])]
    return tuple(row[-1] for row in a)

def homography(points):
    p=quad(points);m=[]
    for (u,v),(x,y) in zip(((0,0),(1,0),(1,1),(0,1)),p):
        m.extend(([u,v,1,0,0,0,-x*u,-x*v,x],[0,0,0,u,v,1,-y*u,-y*v,y]))
    coeff=_solve(m)
    if min(1+coeff[6]*u+coeff[7]*v for u,v in ((0,0),(1,0),(1,1),(0,1)))<.1:
        raise ValueError("UNSTABLE_TRANSFORM")
    return coeff

def map_point(coeff,u,v):
    if any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for x in (u,v)):
        raise ValueError("INVALID_PREVIEW_COORDINATE")
    a,b,c,d,e,f,g,h=coeff;den=g*u+h*v+1
    if den<.1:raise ValueError("UNSTABLE_TRANSFORM")
    x,y=(a*u+b*v+c)/den,(d*u+e*v+f)/den
    if not (-1e-8<=x<=1+1e-8 and -1e-8<=y<=1+1e-8):raise ValueError("OUTSIDE_SOURCE")
    return min(1,max(0,x)),min(1,max(0,y))

def suggest_corners(image):
    """Conservative bright-paper-on-dark-background heuristic.
    Reject clipped pages and weak rectangular support. Always requires review.
    """
    gray=image.convert("L");gray.thumbnail((256,256))
    w,h=gray.size
    if min(w,h)<40:return None
    mask=gray.point(lambda x:255 if x>=185 else 0).filter(ImageFilter.MedianFilter(3))
    pix=mask.load()
    coords=[(x,y) for y in range(h) for x in range(w) if pix[x,y]]
    if not .30*w*h<=len(coords)<=.90*w*h:return None
    if any(x<=1 or y<=1 or x>=w-2 or y>=h-2 for x,y in coords):return None
    tl=min(coords,key=lambda p:p[0]+p[1]);br=max(coords,key=lambda p:p[0]+p[1])
    tr=max(coords,key=lambda p:p[0]-p[1]);bl=min(coords,key=lambda p:p[0]-p[1])
    try:p=quad([(x/(w-1),y/(h-1)) for x,y in (tl,tr,br,bl)])
    except ValueError:return None
    area=sum(p[i][0]*p[(i+1)%4][1]-p[i][1]*p[(i+1)%4][0] for i in range(4))/2
    if not .65<=len(coords)/(area*w*h)<=1.12:return None
    return p

def _page(principal,record,registry,source,page):
    require(principal,"verify_fact",record,registry)
    validate_source(source,Scope(record.institution,record.encounter),source.sha256,len(source.pages),
                    "pdf" if source.media_type=="application/pdf" else "image")
    if source.media_type=="application/pdf":raise ValueError("PHOTO_ONLY")
    if type(page) is not int or not 1<=page<=len(source.pages):raise ValueError("INVALID_PAGE")
    p=source.pages[page-1]
    with Image.open(io.BytesIO(p.derivative)) as im:
        if im.format!="PNG" or im.size!=(p.width,p.height) or im.width*im.height>24_000_000:raise ValueError("INVALID_DERIVATIVE")
        image=im.convert("L")
    return p,image

def inspect_capture(principal,record,registry,source,page=1):
    p,image=_page(principal,record,registry,source,page)
    points=suggest_corners(image)
    require(principal,"verify_fact",record,registry)
    return {"source_sha256":source.sha256,"page":page,"derivative_sha256":p.derivative_sha256,
            "suggested_corners":points,"status":"REVIEW_REQUIRED" if points else "MANUAL_CORNERS_REQUIRED",
            "warnings":list(p.warnings),"automatic_crop":False,"final_export_allowed":False}

def preview_capture(principal,record,registry,source,*,page=1,corners,attest_corners=False,shadow_preview=False):
    if attest_corners is not True or type(shadow_preview) is not bool:raise PermissionError("EXPLICIT_CORNER_REVIEW_REQUIRED")
    p,image=_page(principal,record,registry,source,page)
    q=quad(corners);coeff=homography(q)
    def dist(a,b):return math.hypot((a[0]-b[0])*image.width,(a[1]-b[1])*image.height)
    w=max(dist(q[0],q[1]),dist(q[3],q[2]));h=max(dist(q[0],q[3]),dist(q[1],q[2]))
    scale=min(1,1800/max(w,h),math.sqrt(2_000_000/(w*h)))
    w,h=int(w*scale),int(h*scale)
    if min(w,h)<100:raise ValueError("PREVIEW_TOO_SMALL")
    a,b,c,d,e,f,g,j=coeff
    # Pillow perspective samples output pixels from the displayed source.
    params=(a*image.width/w,b*image.width/h,c*image.width,d*image.height/w,e*image.height/h,f*image.height,g/w,j/h)
    preview=image.transform((w,h),Image.Transform.PERSPECTIVE,params,resample=Image.Resampling.BICUBIC,fillcolor=255)
    if shadow_preview:
        # Optional background flattening, not validated bleed-through removal.
        bg=preview.filter(ImageFilter.GaussianBlur(max(12,min(w,h)/18)))
        preview=ImageChops.subtract(preview,bg,scale=1,offset=240)
    buf=io.BytesIO();preview.save(buf,format="PNG");raw=buf.getvalue()
    if len(raw)>2*1024**2:raise ValueError("PREVIEW_BYTE_LIMIT")
    require(principal,"verify_fact",record,registry)
    return {"source_sha256":source.sha256,"derivative_sha256":p.derivative_sha256,"page":page,
            "corners":q,"preview":raw,"preview_sha256":hashlib.sha256(raw).hexdigest(),"width":w,"height":h,
            "shadow_preview":shadow_preview,"status":"REVIEW_REQUIRED","promotion_allowed":False,"final_export_allowed":False}

def original_polygon(principal,record,registry,source,*,page,corners,bbox):
    p,_=_page(principal,record,registry,source,page)
    if not isinstance(bbox,(tuple,list)) or len(bbox)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in bbox):
        raise ValueError("INVALID_PREVIEW_BOX")
    l,t,r,b=bbox
    if not l<r or not t<b:raise ValueError("INVALID_PREVIEW_BOX")
    c=homography(corners)
    polygon=[_inverse(*map_point(c,u,v),p.orientation) for u,v in ((l,t),(r,t),(r,b),(l,b))]
    return {"source_sha256":source.sha256,"page":page,"original_polygon":polygon,
            "review_only":True,"promotion_allowed":False}
