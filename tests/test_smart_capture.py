import io
import hashlib
import unittest
from dataclasses import replace
from PIL import Image,ImageDraw
from dsa.access_control import SessionRegistry,EncounterRecord
from dsa.source_ingestion import ingest_source
from dsa.smart_capture import quad,homography,map_point,suggest_corners,inspect_capture,preview_capture,original_polygon

CORNERS=((.15,.10),(.85,.14),(.91,.88),(.09,.84))

class SmartCaptureTests(unittest.TestCase):
    def setUp(self):
        self.reg=SessionRegistry();self.user=self.reg.start("fixture","demo",{"resident"})
        self.record=EncounterRecord("capture","demo",{"fixture"})
        self.image=Image.new("RGB",(1000,1000),(35,35,35))
        d=ImageDraw.Draw(self.image)
        d.polygon([(int(x*1000),int(y*1000)) for x,y in CORNERS],fill="white")
        d.line((250,400,750,420),fill="black",width=5)
        self.source=self.ingest(self.image)
    def ingest(self,image,fmt="PNG",exif=None):
        b=io.BytesIO()
        opts={"exif":exif} if exif is not None else {}
        image.save(b,format=fmt,**opts)
        return ingest_source(self.user,self.record,self.reg,b.getvalue(),"image/jpeg" if fmt=="JPEG" else "image/png")
    def test_transform_maps_all_four_corners(self):
        c=homography(CORNERS)
        for (u,v),expected in zip(((0,0),(1,0),(1,1),(0,1)),CORNERS):
            for a,b in zip(map_point(c,u,v),expected):self.assertAlmostEqual(a,b,places=8)
    def test_invalid_geometry_refused(self):
        for p in ([(0,0),(1,1),(0,1),(1,0)],[(0,0),(.1,0),(.1,.1),(0,.1)],
                  [(0,0),(1,0),(1,1),(float("nan"),1)],[(0,0),(1,0),(1,1),(0,2)]):
            with self.subTest(p=p),self.assertRaises(ValueError):quad(p)
    def test_bright_page_suggestion_and_blank_abstention(self):
        q=suggest_corners(self.image);self.assertIsNotNone(q)
        for a,b in zip(q,CORNERS):
            self.assertLess(max(abs(x-y) for x,y in zip(a,b)),.05)
        self.assertIsNone(suggest_corners(Image.new("L",(1000,1000),255)))
        self.assertIsNone(suggest_corners(Image.new("L",(1000,1000),0)))
        out=inspect_capture(self.user,self.record,self.reg,self.source)
        self.assertFalse(out["automatic_crop"]);self.assertEqual(out["status"],"REVIEW_REQUIRED")
    def test_attestation_required_and_source_unchanged(self):
        original=self.source.original;derivative=self.source.pages[0].derivative
        with self.assertRaises(PermissionError):
            preview_capture(self.user,self.record,self.reg,self.source,corners=CORNERS)
        out=preview_capture(self.user,self.record,self.reg,self.source,corners=CORNERS,attest_corners=True)
        self.assertEqual(out["preview_sha256"],hashlib.sha256(out["preview"]).hexdigest())
        self.assertEqual(out["source_sha256"],self.source.sha256)
        self.assertEqual(self.source.original,original);self.assertEqual(self.source.pages[0].derivative,derivative)
        self.assertFalse(out["promotion_allowed"]);self.assertFalse(out["final_export_allowed"])
        with Image.open(io.BytesIO(out["preview"])) as im:
            self.assertEqual(im.size,(out["width"],out["height"]))
            self.assertLessEqual(im.width*im.height,2_000_000)
    def test_optional_shadow_preview_preserves_geometry(self):
        a=preview_capture(self.user,self.record,self.reg,self.source,corners=CORNERS,attest_corners=True)
        b=preview_capture(self.user,self.record,self.reg,self.source,corners=CORNERS,attest_corners=True,shadow_preview=True)
        self.assertEqual((a["corners"],a["width"],a["height"]),(b["corners"],b["width"],b["height"]))
        self.assertNotEqual(a["preview_sha256"],b["preview_sha256"])
        self.assertFalse(b["promotion_allowed"])
    def test_original_polygon_and_exif_orientation(self):
        exif=Image.Exif();exif[274]=6
        s=self.ingest(self.image,"JPEG",exif)
        out=original_polygon(self.user,self.record,self.reg,s,page=1,corners=CORNERS,bbox=[0,0,1,1])
        for a,(x,y) in zip(out["original_polygon"],CORNERS):
            self.assertAlmostEqual(a[0],y);self.assertAlmostEqual(a[1],1-x)
        self.assertTrue(out["review_only"]);self.assertFalse(out["promotion_allowed"])
    def test_scope_and_tampered_derivative_rejected(self):
        with self.assertRaises(PermissionError):
            inspect_capture(self.user,EncounterRecord("other","demo",{"fixture"}),self.reg,self.source)
        changed=replace(self.source,pages=(replace(self.source.pages[0],derivative=b"altered"),))
        with self.assertRaises(ValueError):inspect_capture(self.user,self.record,self.reg,changed)
    def test_revoked_session(self):
        self.reg.end(self.user)
        with self.assertRaises(PermissionError):inspect_capture(self.user,self.record,self.reg,self.source)
