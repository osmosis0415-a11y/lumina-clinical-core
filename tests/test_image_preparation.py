import unittest
from io import BytesIO
import hashlib
from PIL import Image
from dsa.image_preparation import prepare

def sample(size=(800,900),color=30):
    b=BytesIO()
    Image.new("L",size,color).save(b,format="PNG")
    return b.getvalue()

class ImagePreparationTests(unittest.TestCase):
    def test_source_hash_and_warnings(self):
        raw=sample()
        r=prepare(raw)
        self.assertEqual(r["original_sha256"],hashlib.sha256(raw).hexdigest())
        self.assertIn("DARK_IMAGE",r["warnings"])
        self.assertIn("LOW_CONTRAST",r["warnings"])
        self.assertEqual(r["status"],"REVIEW_REQUIRED")
    def test_low_resolution(self):
        self.assertIn("LOW_RESOLUTION",prepare(sample((100,200)))["warnings"])
    def test_pixel_limit(self):
        with self.assertRaises(ValueError): prepare(sample(),max_pixels=100)
    def test_derivative_dimensions(self):
        r=prepare(sample())
        with Image.open(BytesIO(r["derivative"])) as im:
            self.assertEqual(im.size,(800,900))
