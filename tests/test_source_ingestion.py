import hashlib
import unittest
from io import BytesIO
from PIL import Image, ImageDraw
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.source_ingestion import ingest_source, evidence_anchor, MAX_PAGES
from contracts.evidence_v2 import validate_evidence

def photo(orientation=1,fmt="JPEG"):
    im=Image.new("RGB",(800,1000),"white")
    ImageDraw.Draw(im).rectangle((30,40,350,500),fill="black")
    exif=Image.Exif()
    exif[274]=orientation
    b=BytesIO()
    im.save(b,format=fmt,exif=exif)
    return b.getvalue()

def pdf(n=2):
    pages=[Image.new("RGB",(800,1000) if i%2==0 else (1000,800),"white") for i in range(n)]
    for i,im in enumerate(pages):
        ImageDraw.Draw(im).text((20,20),"SYNTHETIC LAB PAGE "+str(i+1),fill="black")
    b=BytesIO()
    pages[0].save(b,format="PDF",save_all=True,append_images=pages[1:])
    return b.getvalue()

class SourceIntakeTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry()
        self.rec=EncounterRecord("case","hospital",{"res"})
        self.user=self.reg.start("res","hospital",{"resident"})

    def ingest(self,raw,media):
        return ingest_source(self.user,self.rec,self.reg,raw,media)

    def anchor(self,s,page=1,bbox=(.1,.2,.3,.4),digest=None):
        return evidence_anchor(self.user,self.rec,self.reg,s,page=page,
            derivative_sha256=digest or s.pages[page-1].derivative_sha256,bbox=bbox)

    def test_camera_preserves_bytes_and_geometry(self):
        raw=photo(6)
        s=self.ingest(raw,"image/jpeg")
        self.assertEqual(s.original,raw)
        self.assertEqual(s.sha256,hashlib.sha256(raw).hexdigest())
        p=s.pages[0]
        self.assertEqual((p.original_width,p.original_height),(800,1000))
        self.assertEqual((p.width,p.height),(1000,800))
        self.assertEqual(p.derivative_sha256,hashlib.sha256(p.derivative).hexdigest())
        self.assertFalse(s.final_export_allowed)

    def test_all_exif_inverse_mappings(self):
        boxes={1:(.1,.2,.3,.4),2:(.7,.2,.9,.4),3:(.7,.6,.9,.8),4:(.1,.6,.3,.8),
               5:(.2,.1,.4,.3),6:(.2,.7,.4,.9),7:(.6,.7,.8,.9),8:(.6,.1,.8,.3)}
        for orientation,expected in boxes.items():
            with self.subTest(orientation=orientation):
                s=self.ingest(photo(orientation),"image/jpeg")
                actual=self.anchor(s)["bbox"]
                for a,e in zip(actual,expected):
                    self.assertAlmostEqual(a,e)

    def test_multipage_pdf_source_hash_and_anchor(self):
        raw=pdf()
        s=self.ingest(raw,"application/pdf")
        self.assertEqual(s.original,raw)
        self.assertEqual([p.number for p in s.pages],[1,2])
        self.assertGreater(s.pages[0].height,s.pages[0].width)
        self.assertGreater(s.pages[1].width,s.pages[1].height)
        anchor=self.anchor(s,2)
        self.assertEqual(anchor,{"page":2,"bbox":[.1,.2,.3,.4],"source_sha256":hashlib.sha256(raw).hexdigest()})
        envelope={"version":2,"anchors":[[anchor]],"extraction":{"source_sha256":s.sha256,
            "encounter_id":"case","candidates":[{"field":"test","transcription":"synthetic",
            "region":"page two","date_as_written":None,"status":"UNVERIFIED"}]}}
        validate_evidence(envelope)

    def test_bad_sources_and_bounds(self):
        for raw,media in [(b"not a file","image/png"),(photo(),"image/png"),
                          (b"%PDF-broken","application/pdf"),(b"no","application/pdf"),
                          (photo(),"image/heic"),(b"","image/jpeg")]:
            with self.subTest(media=media),self.assertRaises(ValueError):
                self.ingest(raw,media)
        with self.assertRaises(ValueError):
            self.ingest(pdf(MAX_PAGES+1),"application/pdf")

    def test_anchor_rejects_wrong_hash_and_geometry(self):
        s=self.ingest(photo(),"image/jpeg")
        for box in [(0,0,0,1),(-1,0,1,1),(0,0,float("nan"),1),(False,0,1,1)]:
            with self.assertRaises(ValueError):
                self.anchor(s,bbox=box)
        with self.assertRaises(ValueError):
            self.anchor(s,digest="wrong")
        with self.assertRaises(ValueError):
            evidence_anchor(self.user,self.rec,self.reg,s,page=2,derivative_sha256="wrong",bbox=[0,0,1,1])

    def test_scope_isolation(self):
        s=self.ingest(photo(),"image/jpeg")
        foreign=self.reg.start("other","other-hospital",{"resident"})
        rec=EncounterRecord("case","other-hospital",{"other"})
        with self.assertRaises(PermissionError):
            ingest_source(foreign,self.rec,self.reg,photo(),"image/jpeg")
        with self.assertRaises(PermissionError):
            evidence_anchor(foreign,rec,self.reg,s,page=1,derivative_sha256=s.pages[0].derivative_sha256,bbox=[0,0,1,1])
