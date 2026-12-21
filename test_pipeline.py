import csv
import hashlib
import json
import math
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

from fcs import read_text
from pipeline import (DEFAULT_CONFIG, config_for, connect, import_run, init_db,
                      int_count, render_report, rows, run_pipeline, summarize)
from simulate import generate, fixture_counts


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name)
        cls.cfg=config_for(DEFAULT_CONFIG)
        cls.manifest, cls.export=generate(cls.root/"input",cls.cfg)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.db=connect(":memory:")
        init_db(self.db)

    def tearDown(self):
        self.db.close()

    def load(self,manifest=None,export=None,source="synthetic_demo",workspace=None,version=None):
        import_run(self.db,manifest or self.manifest,export or self.export,DEFAULT_CONFIG,
                   source,"TEST",workspace,version)

    def modified_export(self,operation):
        with self.export.open(newline="") as f:
            reader=csv.DictReader(f);table=list(reader);fields=reader.fieldnames
        operation(table)
        path=self.root/"modified.csv"
        with path.open("w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(table)
        return path

    def test_fcs_payload_matches_counts(self):
        """Decode stored float32 events and recompute fixture counts independently of writer."""
        with self.export.open(newline="") as f:
            for row in csv.DictReader(f):
                path=self.manifest.parent/"raw"/row["Sample"]
                text=read_text(path);data=path.read_bytes()
                begin=int(data[26:34]);end=int(data[34:42])
                self.assertEqual(int(text["$BEGINDATA"]),begin)
                self.assertEqual(int(text["$ENDDATA"]),end)
                self.assertEqual(len(data)-1,end)
                fmt="<"+"f"*int(text["$PAR"])
                events=list(struct.iter_unpack(fmt,data[begin:end+1]))
                self.assertEqual(len(events),int(text["$TOT"]))
                counts=fixture_counts(events,self.cfg["channels"])
                self.assertEqual({g["column"]:str(counts[g["id"]]) for g in self.cfg["gates"]},
                                 {g["column"]:row[g["column"]] for g in self.cfg["gates"]})

    def test_import_normalized(self):
        self.load()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM animal").fetchone()[0],18)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM gate_count").fetchone()[0],270)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_qc_exclusions(self):
        self.load()
        failed=rows(self.db,"SELECT mouse_id,low_viability,low_event_count FROM sample_qc WHERE qc_status='EXCLUDE' ORDER BY week")
        self.assertEqual(failed,[{"mouse_id":"W04-M06","low_viability":1,"low_event_count":0},{"mouse_id":"W16-M06","low_viability":0,"low_event_count":1}])

    def test_mouse_weighted_summary(self):
        self.load()
        sample=rows(self.db,"SELECT frequency_pct,numerator_events,denominator_events FROM mouse_endpoints WHERE cohort_id='W04' AND endpoint_id='macrophage_fraction' AND qc_status='PASS'")
        summary=next(r for r in summarize(self.db) if r["cohort_id"]=="W04" and r["endpoint_id"]=="macrophage_fraction")
        mean=sum(r["frequency_pct"] for r in sample)/len(sample)
        self.assertEqual(summary["n_valid"],5)
        self.assertAlmostEqual(summary["mean_pct"],mean)
        self.assertAlmostEqual(summary["sd_pct"],math.sqrt(sum((r["frequency_pct"]-mean)**2 for r in sample)/4))
        pooled=100*sum(r["numerator_events"] for r in sample)/sum(r["denominator_events"] for r in sample)
        self.assertNotAlmostEqual(mean,pooled)

    def test_zero_denominator(self):
        self.load()
        with self.db:
            self.db.execute("UPDATE gate_count SET event_count=0 WHERE sample_id='W04-M01-AO' AND gate_id IN ('monocytes','ly6chi')")
        self.assertIsNone(self.db.execute("SELECT frequency_pct FROM mouse_endpoints WHERE sample_id='W04-M01-AO' AND endpoint_id='ly6chi_fraction'").fetchone()[0])
        self.assertEqual(self.db.execute("SELECT n_valid FROM cohort_summary WHERE cohort_id='W04' AND endpoint_id='ly6chi_fraction'").fetchone()[0],4)

    def test_missing_export_row(self):
        with self.assertRaisesRegex(ValueError,"Missing FlowJo rows"):
            self.load(export=self.modified_export(lambda t:t.pop()))

    def test_duplicate_export_row(self):
        with self.assertRaisesRegex(ValueError,"duplicated"):
            self.load(export=self.modified_export(lambda t:t.append(t[0])))

    def test_parent_count_inconsistency(self):
        with self.assertRaisesRegex(ValueError,"exceeds its parent"):
            self.load(export=self.modified_export(lambda t:t[0].update({"CD45+ | Count":"100000"})))

    def test_root_count_mismatch(self):
        with self.assertRaisesRegex(ValueError,"do not match"):
            self.load(export=self.modified_export(lambda t:t[0].update({"All events | Count":"10"})))

    def test_bad_count(self):
        for value in ("NaN","-1","2.5","Infinity"):
            with self.subTest(value=value),self.assertRaises(ValueError):
                int_count(value)
        self.assertEqual(int_count("5.00"),5)

    def test_flowjo_provenance_required(self):
        with self.assertRaisesRegex(ValueError,"saved workspace"):
            self.load(source="flowjo")
        workspace=self.root/"test-only.wsp"
        workspace.write_text("test-only synthetic stub, not FlowJo output")
        self.load(source="flowjo",workspace=workspace,version="test-only")
        run=dict(self.db.execute("SELECT * FROM analysis_run").fetchone())
        self.assertEqual(run["workspace_sha256"],hashlib.sha256(workspace.read_bytes()).hexdigest())

    def test_all_report_files(self):
        self.load()
        out=self.root/"report";out.mkdir(exist_ok=True)
        result=render_report(self.db,out)
        self.assertEqual(result,{"samples":18,"passed":16,"excluded":2,"endpoints":8})
        self.assertIn("Synthetic demonstration",(out/"report.html").read_text())
        self.assertEqual(json.loads((out/"provenance.json").read_text())["source"],"synthetic_demo")
        for name in ("cohort_summary.csv","sample_qc.csv","mouse_endpoints.csv","progression.csv","gate_frequencies.csv","acquisition_manifest.csv"):
            self.assertGreater((out/name).stat().st_size,100)

    def test_invalid_import_leaves_no_database(self):
        out=self.root/"rejected"
        bad=self.modified_export(lambda t:t.pop())
        with self.assertRaises(ValueError):
            run_pipeline(out,self.manifest,bad,DEFAULT_CONFIG,"synthetic_demo","TEST")
        self.assertFalse((out/"analysis.sqlite3").exists())
        self.assertFalse((out/"analysis.pending.sqlite3").exists())


if __name__=="__main__":
    unittest.main()
