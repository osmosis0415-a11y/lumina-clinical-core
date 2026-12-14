import unittest
from dsa.investigation_table_review import _page_hints, _valid_date, analyze_investigation_tables
from dsa.access_control import EncounterRecord, SessionRegistry
from dsa.source_ingestion import ingest_source
from PIL import Image
import io

def token(i,text,x,y,w=.08,h=.025):
    return {"id":str(i),"text":text,"box":[x,y,x+w,y+h]}

def base(panel="COMPLETE HAEMOGRAM", test="Hb"):
    return [token(0,panel,.05,.10,.55),token(1,"Date",.05,.20),
            token(2,"3/7",.42,.20),token(3,"4/7",.62,.20),
            token(4,test,.05,.30)]

class InvestigationTableTests(unittest.TestCase):
    def test_date_column_and_blank_cell(self):
        rows=base()+[token(5,"8.45",.43,.30,.05)]
        cells,notes=_page_hints(rows)
        self.assertEqual(notes,[])
        self.assertEqual(len(cells),1)
        self.assertEqual((cells[0]["test"],cells[0]["date_as_written"],cells[0]["value_as_written"]),
                         ("hemoglobin","3/7","8.45"))
        self.assertEqual(cells[0]["status"],"REVIEW_REQUIRED")

    def test_reference_range_and_unaligned_value_not_used(self):
        rows=base()+[token(5,"12-15",.24,.30),token(6,"9.5",.82,.30),
                     token(7,"10.1",.43,.38,.05)]
        self.assertEqual(_page_hints(rows)[0],[])

    def test_no_date_label_no_assignment(self):
        rows=[r for r in base() if r["text"]!="Date"]+[token(5,"9.5",.43,.30)]
        self.assertEqual(_page_hints(rows)[0],[])
        self.assertTrue(_page_hints(rows)[1])

    def test_invalid_date_and_no_year_expansion(self):
        self.assertFalse(_valid_date("31/4"))
        self.assertFalse(_valid_date("29/2/25"))
        self.assertTrue(_valid_date("29/2"))
        self.assertTrue(_valid_date("3/7/26"))

    def test_competing_cell_values_remain(self):
        cells,_=_page_hints(base()+[token(5,"8.3",.43,.30,.03),
                                   token(6,"8.8",.46,.30,.03)])
        self.assertEqual(len(cells),2)
        self.assertTrue(all(c["cell_conflict"] for c in cells))

    def test_crossed_out_or_combined_tokens_not_parsed(self):
        rows=base()+[token(5,"8.3 / 8.8",.43,.30),token(6,"[unreadable]",.63,.30)]
        self.assertEqual(_page_hints(rows)[0],[])

    def test_repeated_abg_date_keeps_columns_distinct(self):
        rows=base("ABG","pH")
        rows[3]["text"]="3/7"
        rows += [token(5,"7.31",.43,.30,.05),token(6,"7.39",.63,.30,.05),
                 token(7,"Time",.05,.26),token(8,"06:00",.43,.26,.05),
                 token(9,"12:00",.63,.26,.05)]
        cells,_=_page_hints(rows)
        self.assertEqual(len(cells),4)
        self.assertEqual({c["date_row_id"] for c in cells},{"2","3"})
        self.assertEqual({c["test"] for c in cells},{"ph","sample_time"})

    def test_panel_boundaries(self):
        rows=base()+[token(5,"8.2",.43,.30,.04),token(6,"RFT",.05,.45),
                     token(7,"S. Cr",.05,.60),token(8,"2.5",.43,.60,.04)]
        cells,notes=_page_hints(rows)
        self.assertEqual(len(cells),1)
        self.assertEqual(cells[0]["panel"],"CBC")
        self.assertTrue(notes)

    def test_overlapping_panel_headings_abstain(self):
        rows=base()+[token(5,"RFT",.6,.10)]
        self.assertEqual(_page_hints(rows),([],["OVERLAPPING_PANEL_HEADINGS"]))

    def test_authorized_wrapper_and_identity_conflict(self):
        reg=SessionRegistry()
        user=reg.start("reviewer","demo",{"resident"})
        record=EncounterRecord("fictional","demo",{"reviewer"})
        def pair(identity,offset):
            im=Image.new("RGB",(800,1000),"white")
            im.putpixel((offset,0),(0,0,0))
            b=io.BytesIO();im.save(b,format="PNG")
            source=ingest_source(user,record,reg,b.getvalue(),"image/png")
            rows=base()+[token(5,"8.2",.43,.30,.04),token(6,"UHID "+identity,.05,.02,.30)]
            evidence={"version":2,"extraction":{"source_sha256":source.sha256,
                "encounter_id":"fictional","candidates":[{"field":"progress.ocr_line",
                "transcription":r["text"],"region":"line","date_as_written":None,
                "status":"UNVERIFIED"} for r in rows]},
                "anchors":[[{"source_sha256":source.sha256,"page":1,"bbox":r["box"]}] for r in rows]}
            return source,evidence
        a=pair("FICTION-A",1)
        out=analyze_investigation_tables(user,record,reg,[a])
        self.assertFalse(out["promotion_allowed"])
        self.assertFalse(out["final_export_allowed"])
        self.assertEqual(len(out["pages"][0]["cells"]),1)
        out=analyze_investigation_tables(user,record,reg,[a,pair("FICTION-B",2)])
        self.assertEqual(out["status"],"QUARANTINED")
        self.assertEqual(out["pages"],[])
        reg.end(user)
        with self.assertRaises(PermissionError):
            analyze_investigation_tables(user,record,reg,[a])
