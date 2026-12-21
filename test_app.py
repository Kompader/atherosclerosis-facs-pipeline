"""Integration tests for the guided local research workbench."""
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from zipfile import ZipFile

from app import (base_panel, create_analysis, finalize, handler_for, settings_config,
                 stage_real, parse_multipart)
from simulate import generate


def demo_settings(**changes):
    return {"mode":"demo","run_id":"TEST-001","study":"Aortic study","question":"How do populations differ?",
            "endpoints":[{"id":"macrophage_fraction","denominator":"cd45"},
                         {"id":"ly6chi_fraction","denominator":"monocytes"}],
            "qc":{"min_events":1000,"min_live_pct":65,"min_cd45":100},**changes}


def multipart(settings,files=None):
    boundary="AtheroflowBoundary8844"
    data=[f'--{boundary}\r\nContent-Disposition: form-data; name="settings"\r\n\r\n'.encode(),
          json.dumps(settings).encode(),b"\r\n"]
    for role,items in (files or {}).items():
        for name,body in items:
            data.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{role}"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode(),body,b"\r\n"])
    data.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}",b"".join(data)


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_endpoint_selection_keeps_parent_lineage(self):
        panel,_=settings_config(demo_settings())
        ids={g["id"] for g in panel["gates"]}
        self.assertTrue({"events","cells","singlets","live","cd45","myeloid","non_neutrophils","monocytes","ly6chi","macrophages"}<=ids)
        self.assertNotIn("cd4",ids)
        self.assertEqual(len(panel["endpoints"]),2)

    def test_invalid_endpoint_and_qc_rejected(self):
        for changes in ({"endpoints":[]},{"endpoints":[{"id":"ly6chi_fraction","denominator":"cd4"}]},
                        {"qc":{"min_events":0,"min_cd45":10,"min_live_pct":65}}):
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                settings_config(demo_settings(**changes))

    def test_alternative_valid_denominator(self):
        panel,_=settings_config(demo_settings(endpoints=[{"id":"ly6chi_fraction","denominator":"cd45"}]))
        self.assertEqual(panel["endpoints"][0]["denominator"],"cd45")
        self.assertIn("Leukocytes",panel["endpoints"][0]["label"])

    def test_real_review_required(self):
        with self.assertRaisesRegex(ValueError,"FlowJo version"):
            settings_config(demo_settings(mode="flowjo",sample_column="Sample"))
        with self.assertRaisesRegex(ValueError,"preparation checks"):
            settings_config(demo_settings(mode="flowjo",sample_column="Sample",flowjo_version="test"))

    def test_multipart_preserves_file_bytes(self):
        settings=demo_settings()
        blob=b"FCS3.1  \x00\x0a\x0d\xff\r\n"
        header,body=multipart(settings,{"fcs":[("fixture.fcs",blob)]})
        actual,files=parse_multipart(header,body)
        self.assertEqual(actual,settings);self.assertEqual(files["fcs"][0][1],blob)

    def test_demo_report_and_finalize(self):
        data=create_analysis(self.root,demo_settings(),{})
        self.assertEqual(len(data["qc"]),18)
        self.assertEqual(sum(q["qc_status"]=="PASS" for q in data["qc"]),16)
        self.assertEqual(len(data["summary"]),6)
        directory=self.root/data["token"]
        self.assertFalse((directory/"report.html").exists())
        with self.assertRaises(ValueError):finalize(directory,{"reviewed":False})
        finalize(directory,{"reviewed":True,"notes":"Reviewed exclusions."})
        report=(directory/"report.html").read_text()
        self.assertIn("Reviewed exclusions.",report);self.assertIn("Aortic study",report)
        self.assertIn("Synthetic demonstration",report)
        with ZipFile(directory/"report-bundle.zip") as z:
            self.assertIn("analysis.sqlite3",z.namelist())
            self.assertIn("panel.json",z.namelist())
            self.assertIn("review.json",z.namelist())
            self.assertFalse(any(n.endswith(".fcs") for n in z.namelist()))
        with self.assertRaisesRegex(ValueError,"already finalized"):
            finalize(directory,{"reviewed":True})

    def test_real_upload_path_with_synthetic_test_fixture(self):
        """Tests only local import mechanics; does not run or validate FlowJo."""
        settings=demo_settings(mode="flowjo",sample_column="Sample",flowjo_version="TEST FIXTURE",
                               checks=dict.fromkeys(("compensation","gating","count_export"),True))
        panel,_=settings_config(settings)
        manifest,export=generate(self.root/"fixture",panel)
        files={"manifest":[("manifest.csv",manifest.read_bytes())],
               "export":[("counts.csv",export.read_bytes())],
               "workspace":[("test-only.wsp",b"synthetic test stub; not a real workspace")],
               "fcs":[(p.name,p.read_bytes()) for p in (manifest.parent/"raw").glob("*.fcs")]}
        data=create_analysis(self.root/"runs",settings,files)
        self.assertEqual(len(data["qc"]),18)
        self.assertIsNotNone(data["study"]["original_manifest_sha256"])
        self.assertEqual(len(data["summary"]),6)

    def test_http_full_workflow(self):
        server=ThreadingHTTPServer(("127.0.0.1",0),handler_for(self.root))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base) as res:self.assertIn(b"AtheroFlow",res.read())
            with urlopen(base+"/api/panel") as res:self.assertEqual(len(json.load(res)["endpoints"]),10)
            header,body=multipart(demo_settings())
            req=Request(base+"/api/analyze",data=body,headers={"Content-Type":header})
            with urlopen(req) as res:data=json.load(res)
            path="/runs/"+data["token"]+"/report.html"
            with self.assertRaises(HTTPError):urlopen(base+path)
            req=Request(base+"/api/runs/"+data["token"]+"/finalize",data=json.dumps({"reviewed":True,"notes":"HTTP workflow"}).encode(),headers={"Content-Type":"application/json"})
            with urlopen(req) as res:self.assertIn("report-bundle.zip",json.load(res)["files"])
            with urlopen(base+path) as res:self.assertIn(b"HTTP workflow",res.read())
            with urlopen(base+"/runs/"+data["token"]+"/report-bundle.zip") as res:
                with ZipFile(io.BytesIO(res.read())) as z:self.assertIn("report.html",z.namelist())
        finally:
            server.shutdown();server.server_close();thread.join()


if __name__=="__main__":unittest.main()
