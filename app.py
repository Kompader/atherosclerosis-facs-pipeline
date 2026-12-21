"""Local guided cytometry workflow using the SQL pipeline; no external services."""
import argparse
import csv
from contextlib import closing
from copy import deepcopy
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import mimetypes
from pathlib import Path
import re
import shutil
import sqlite3
import uuid
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

from fcs import sha256
from pipeline import (DEFAULT_CONFIG, ROOT, config_for, connect, init_db, import_run,
                      render_report, rows, summarize)
from simulate import MANIFEST_FIELDS, generate

MAX_UPLOAD = 128 * 1024 * 1024
ARTIFACTS = {"report.html", "sample_qc.csv", "mouse_endpoints.csv", "cohort_summary.csv",
             "progression.csv", "gate_frequencies.csv", "acquisition_manifest.csv",
             "provenance.json", "review.json", "panel.json", "analysis.sqlite3", "report-bundle.zip"}
ASSETS = {"/": "index.html", "/style.css": "style.css", "/app.js": "app.js"}
RUN_ID = re.compile(r"^[a-f0-9]{32}$")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_. -]{0,199}$")
CHECKS = ("compensation", "gating", "count_export")


def base_panel():
    config = config_for(DEFAULT_CONFIG)
    config["endpoints"] += [
        {"id":"t_cell_fraction","gate":"t_cells","denominator":"cd45","label":"T cells / CD45+"},
        {"id":"myeloid_fraction","gate":"myeloid","denominator":"cd45","label":"Myeloid-enriched / CD45+"}
    ]
    return config


def text(value, label, maximum, required=True):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise ValueError(f"{label}: enter {'1–' if required else 'up to '}{maximum} characters.")
    return value.strip()


def settings_config(settings):
    """Select endpoints and retain only their ancestors plus mandatory QC gates."""
    mode=settings.get("mode")
    if mode not in ("demo","flowjo"):
        raise ValueError("Choose demo or FlowJo import.")
    base=base_panel()
    run_id=text(settings.get("run_id",""),"Run ID",64)
    study=text(settings.get("study",""),"Study title",120)
    question=text(settings.get("question",""),"Research question",500,False)
    supplied=settings.get("endpoints")
    if not isinstance(supplied,list) or not 1<=len(supplied)<=len(base["endpoints"]):
        raise ValueError("Select at least one available population.")
    presets={e["id"]:e for e in base["endpoints"]}
    gates={g["id"]:g for g in base["gates"]}
    endpoints=[];seen=set();required={"events","live","cd45"}
    for item in supplied:
        if not isinstance(item,dict): raise ValueError("Invalid population selection.")
        key=item.get("id")
        if key not in presets or key in seen: raise ValueError("Unknown or duplicate population.")
        original=presets[key]
        denominator=item.get("denominator")
        x=gates[original["gate"]]["parent"]; ancestors=[]
        while x is not None:
            ancestors.append(x);x=gates[x]["parent"]
        if denominator not in ancestors: raise ValueError("Denominator must be an ancestor of the population.")
        seen.add(key)
        endpoint=deepcopy(original);endpoint["denominator"]=denominator
        if denominator!=original["denominator"]:
            endpoint["label"]=gates[original["gate"]]["label"]+" / "+gates[denominator]["label"]
        endpoints.append(endpoint);required.update([original["gate"],denominator])
    for gate in tuple(required):
        x=gates[gate]["parent"]
        while x is not None:
            required.add(x);x=gates[x]["parent"]
    base["gates"]=[g for g in base["gates"] if g["id"] in required]
    base["endpoints"]=endpoints
    q=settings.get("qc",{})
    for key in ("min_events","min_cd45"):
        v=q.get(key)
        if type(v) is not int or not 1<=v<=2**31-1:
            raise ValueError(f"{key}: enter a positive whole number.")
    v=q.get("min_live_pct")
    if type(v) not in (int,float) or not 0<=v<=100:
        raise ValueError("Viability threshold must be between 0 and 100.")
    base["qc"]={k:q[k] for k in ("min_events","min_live_pct","min_cd45")}
    aliases=settings.get("aliases",{})
    if not isinstance(aliases,dict): raise ValueError("Invalid alias mapping.")
    if mode=="flowjo":
        base["sample_column"]=text(settings.get("sample_column",""),"Sample column",160)
        for gate in base["gates"]:
            gate["column"]=text(aliases.get(gate["id"],gate["column"]),"Export column",160)
        version=text(settings.get("flowjo_version",""),"FlowJo version",80)
        checks=settings.get("checks",{})
        if not isinstance(checks,dict) or not all(checks.get(k) is True for k in CHECKS):
            raise ValueError("Confirm the three manual FlowJo preparation checks before analysis.")
    else:
        version=None
    base["study"]={"title":study,"question":question,"run_id":run_id,"source":mode}
    return base,version


def parse_multipart(content_type, body):
    if not content_type.startswith("multipart/form-data"):
        raise ValueError("Expected multipart form data.")
    message=BytesParser(policy=policy.default).parsebytes(
        b"Content-Type: "+content_type.encode("ascii")+b"\r\nMIME-Version: 1.0\r\n\r\n"+body)
    if not message.is_multipart(): raise ValueError("Invalid multipart request.")
    fields={};files={}
    for part in message.iter_parts():
        name=part.get_param("name",header="content-disposition")
        filename=part.get_filename()
        payload=part.get_payload(decode=True)
        if payload is None or not name: raise ValueError("Invalid form part.")
        if filename is None:
            if name in fields: raise ValueError("Duplicate form field.")
            fields[name]=payload.decode("utf-8")
        else:
            if name not in {"manifest","export","workspace","fcs"}:
                raise ValueError("Unexpected uploaded file.")
            # The browser filename is descriptive only; no user path is honored.
            filename=filename.replace("\\","/").split("/")[-1]
            if not NAME.fullmatch(filename) or filename in {".",".."}:
                raise ValueError("Use simple file names containing letters, numbers, spaces, dots, dashes or underscores.")
            files.setdefault(name,[]).append((filename,payload))
    if "settings" not in fields: raise ValueError("Missing study settings.")
    return json.loads(fields["settings"]),files


def stage_real(directory,files):
    source=directory/"source";source.mkdir()
    raw=source/"raw";raw.mkdir()
    paths={}
    for role,filename in [("manifest","original_manifest.csv"),("export","flowjo-counts.csv"),("workspace","analysis.wsp")]:
        items=files.get(role,[])
        if len(items)!=1: raise ValueError(f"Select exactly one {role} file.")
        path=source/filename;path.write_bytes(items[0][1]);paths[role]=path
    seen=set()
    for filename,body in files.get("fcs",[]):
        if not filename.lower().endswith(".fcs") or filename in seen:
            raise ValueError("Upload unique .fcs file names.")
        seen.add(filename);(raw/filename).write_bytes(body)
    if not seen: raise ValueError("Select your raw FCS files.")
    manifest=source/"manifest.csv"
    with paths["manifest"].open(encoding="utf-8-sig",newline="") as f, manifest.open("w",encoding="utf-8",newline="") as out:
        reader=csv.DictReader(f)
        names=reader.fieldnames or []
        if len(names)!=len(set(names)) or not set(MANIFEST_FIELDS)<=set(names):
            raise ValueError("Manifest is missing required columns or has duplicate headers.")
        writer=csv.DictWriter(out,fieldnames=MANIFEST_FIELDS);writer.writeheader()
        matched=set()
        for row in reader:
            if None in row or any(row.get(k) is None or not row[k].strip() for k in MANIFEST_FIELDS):
                raise ValueError("Manifest contains an incomplete row.")
            basename=row["fcs_file"].replace("\\","/").split("/")[-1]
            if basename not in seen or basename in matched:
                raise ValueError(f"Manifest FCS file missing or duplicate: {basename}")
            matched.add(basename)
            writer.writerow({k:row[k] if k!="fcs_file" else "raw/"+basename for k in MANIFEST_FIELDS})
        if matched!=seen:
            raise ValueError("Uploaded FCS files must match the manifest exactly.")
    return manifest,paths["export"],paths["workspace"],sha256(paths["manifest"])


def create_analysis(root,settings,files):
    cfg,version=settings_config(settings)
    token=uuid.uuid4().hex
    directory=root/token;directory.mkdir(parents=True)
    try:
        panel=directory/"panel.json";panel.write_text(json.dumps(cfg,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
        config_for(panel)
        if settings["mode"]=="demo":
            if files: raise ValueError("Demo mode does not accept uploaded files.")
            manifest,export=generate(directory/"source",cfg)
            workspace=None;original_hash=None;source="synthetic_demo"
        else:
            manifest,export,workspace,original_hash=stage_real(directory,files)
            source="flowjo"
        with closing(connect(directory/"analysis.sqlite3")) as db:
            init_db(db)
            import_run(db,manifest,export,panel,source,cfg["study"]["run_id"],workspace,version)
        (directory/"study.json").write_text(json.dumps({"title":cfg["study"]["title"],"question":cfg["study"]["question"],
            "mode":settings["mode"],"original_manifest_sha256":original_hash,
            "flowjo_preparation_confirmed":settings["mode"]=="flowjo"},indent=2),encoding="utf-8")
        return analysis_data(directory)
    except Exception:
        shutil.rmtree(directory)
        raise


def analysis_data(directory):
    study=json.loads((directory/"study.json").read_text())
    panel=json.loads((directory/"panel.json").read_text())
    with closing(connect(directory/"analysis.sqlite3")) as db:
        qc=rows(db,"SELECT * FROM sample_qc ORDER BY week,mouse_id")
        data={"token":directory.name,"study":study,"panel":panel,"qc":qc,
              "summary":summarize(db),"progression":rows(db,"SELECT * FROM progression ORDER BY endpoint_id,week,cohort_id"),
              "cohorts":rows(db,"SELECT c.cohort_id,c.genotype,c.diet,c.week,COUNT(a.mouse_id) AS animals FROM cohort c JOIN animal a USING(cohort_id) GROUP BY c.cohort_id ORDER BY c.week,c.cohort_id"),
              "endpoints":rows(db,"SELECT * FROM endpoint ORDER BY endpoint_id")}
    data["finalized"]=(directory/"report-bundle.zip").is_file()
    return data


def finalize(directory,settings):
    if settings.get("reviewed") is not True: raise ValueError("Confirm you reviewed the QC flags.")
    notes=text(settings.get("notes",""),"Review notes",2000,False)
    if (directory/"review.json").exists(): raise ValueError("This run is already finalized. Start a new run to revise it.")
    study=json.loads((directory/"study.json").read_text())
    review={"study_title":study["title"],"research_question":study["question"],
            "qc_review_confirmed":True,"review_notes":notes,
            "original_manifest_sha256":study["original_manifest_sha256"],
            "flowjo_preparation_confirmed":study["flowjo_preparation_confirmed"]}
    with closing(connect(directory/"analysis.sqlite3")) as db:
        render_report(db,directory,review=review)
    (directory/"review.json").write_text(json.dumps(review,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    with ZipFile(directory/"report-bundle.zip","w",ZIP_DEFLATED) as bundle:
        for name in sorted(ARTIFACTS-{"report-bundle.zip"}):
            path=directory/name
            if path.is_file():bundle.write(path,name)
    return {"token":directory.name,"files":sorted(p.name for p in directory.iterdir() if p.name in ARTIFACTS)}


def handler_for(root):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, body, kind, disposition=None):
            self.send_response(status);self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
            if disposition:self.send_header("Content-Disposition",disposition)
            self.end_headers();self.wfile.write(body)
        def api(self,status,value):
            self.respond(status,json.dumps(value,ensure_ascii=False,allow_nan=False).encode("utf-8"),"application/json; charset=utf-8")
        def allowed(self):
            host=self.headers.get("Host","")
            return host.split(":")[0] in ("localhost","127.0.0.1") and self.headers.get("Origin") in (None,"http://"+host)
        def directory(self,token):
            if not RUN_ID.fullmatch(token) or not (root/token/"study.json").is_file():
                raise ValueError("Analysis run not found.")
            return root/token
        def do_GET(self):
            if not self.allowed():self.api(403,{"error":"Local requests only."});return
            path=urlsplit(self.path).path
            try:
                if path in ASSETS:
                    asset=ROOT/"web"/ASSETS[path]
                    self.respond(200,asset.read_bytes(),mimetypes.guess_type(asset.name)[0]+"; charset=utf-8")
                elif path=="/api/panel":self.api(200,base_panel())
                elif path=="/api/manifest-template":
                    content=",".join(MANIFEST_FIELDS)+"\r\n"
                    self.respond(200,content.encode(),"text/csv; charset=utf-8",'attachment; filename="manifest-template.csv"')
                elif path.startswith("/runs/"):
                    parts=path.split("/")
                    if len(parts)!=4 or parts[3] not in ARTIFACTS:raise ValueError("Artifact not found.")
                    artifact=self.directory(parts[2])/parts[3]
                    if not artifact.is_file() or not (artifact.parent/"review.json").exists():raise ValueError("Finalize the QC review before downloading.")
                    mime=mimetypes.guess_type(artifact.name)[0] or "application/octet-stream"
                    self.respond(200,artifact.read_bytes(),mime,None if artifact.name=="report.html" else 'attachment; filename="'+artifact.name+'"')
                else:self.api(404,{"error":"Not found."})
            except (ValueError,OSError) as exc:self.api(404,{"error":str(exc)})
        def do_POST(self):
            if not self.allowed(): self.api(403,{"error":"Local requests only."});return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_UPLOAD: raise ValueError("Request exceeds limit of 128 MiB or is empty.")
                data=self.rfile.read(length);path=urlsplit(self.path).path
                if path=="/api/analyze":
                    settings,files=parse_multipart(self.headers.get("Content-Type",""),data)
                    self.api(201,create_analysis(root,settings,files))
                elif re.fullmatch(r"/api/runs/[a-f0-9]{32}/finalize",path):
                    if self.headers.get_content_type()!="application/json":raise ValueError("Expected JSON review.")
                    self.api(200,finalize(self.directory(path.split("/")[3]),json.loads(data)))
                else:self.api(404,{"error":"Not found."})
            except (ValueError,KeyError,TypeError,AttributeError,OSError,sqlite3.Error) as exc:
                self.api(400,{"error":str(exc)})
    return Handler


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8000)
    p.add_argument("--runs",type=Path,default=ROOT/"build"/"workbench")
    args=p.parse_args();args.runs.mkdir(parents=True,exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1",args.port),handler_for(args.runs.resolve())) as server:
        print(f"AtheroFlow Workbench: http://127.0.0.1:{args.port}",flush=True)
        try:server.serve_forever()
        except KeyboardInterrupt:pass


if __name__=="__main__":main()
