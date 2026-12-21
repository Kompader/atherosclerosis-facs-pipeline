"""Import FlowJo Table Editor count exports into SQLite and generate reports."""
import argparse
import csv
import html
import json
import math
import sqlite3
from contextlib import closing
from decimal import Decimal, InvalidOperation
from pathlib import Path
from fcs import read_text, sha256
from simulate import generate, MANIFEST_FIELDS

ROOT=Path(__file__).resolve().parent
DEFAULT_CONFIG=ROOT/"config/panel.json"


def config_for(path):
    cfg=json.loads(Path(path).read_text(encoding="utf-8"))
    gates={}
    columns={cfg["sample_column"]}
    for g in cfg["gates"]:
        key=g["id"]
        if key in gates or g["column"] in columns or (g["parent"] is not None and g["parent"] not in gates):
            raise ValueError("Gate IDs and export columns must be unique; list parents before children.")
        if g["parent"] is None and key!="events":
            raise ValueError("Only events may be the root.")
        gates[key]=g;columns.add(g["column"])
    if gates.get("events",{}).get("parent","missing") is not None or not {"live","cd45"}<=gates.keys():
        raise ValueError("Expected events, live and cd45 gates.")
    endpoint_ids=set()
    for e in cfg["endpoints"]:
        if e["id"] in endpoint_ids or e["gate"] not in gates or e["denominator"] not in gates:
            raise ValueError("Invalid endpoint.")
        endpoint_ids.add(e["id"])
        ancestor=gates[e["gate"]]["parent"]
        while ancestor is not None and ancestor!=e["denominator"]:
            ancestor=gates[ancestor]["parent"]
        if ancestor is None:
            raise ValueError("Endpoint denominator must be an ancestor of its gate.")
    if not endpoint_ids:
        raise ValueError("Configure at least one endpoint.")
    qc=cfg["qc"]
    if type(qc["min_events"]) is not int or qc["min_events"]<=0 or type(qc["min_cd45"]) is not int or qc["min_cd45"]<=0 or not 0<=qc["min_live_pct"]<=100:
        raise ValueError("Invalid QC thresholds.")
    return cfg


def read_csv(path,required):
    with Path(path).open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        names=reader.fieldnames or []
        if len(names)!=len(set(names)) or not set(required)<=set(names):
            raise ValueError(f"{Path(path).name}: missing or duplicate header(s): {set(required)-set(names)}")
        for i,r in enumerate(reader,2):
            if None in r or any(r.get(k) is None or not r[k].strip() for k in required):
                raise ValueError(f"{Path(path).name}:{i}: incomplete row")
            yield {k:v.strip() if v is not None else v for k,v in r.items()}


def int_count(value):
    try:
        num=Decimal(value)
        if not num.is_finite() or num<0 or num!=num.to_integral_value() or num>2**63-1:
            raise ValueError()
        return int(num)
    except (InvalidOperation,ValueError,OverflowError):
        raise ValueError(f"Expected nonnegative whole event count, got {value!r}.") from None


def import_run(db,manifest,export,config_path,source,run_id,workspace=None,flowjo_version=None):
    """Validate and load exactly one run atomically. Inputs remain unchanged."""
    cfg=config_for(config_path)
    manifest,export=Path(manifest),Path(export)
    if source not in ("synthetic_demo","flowjo") or not run_id.strip():
        raise ValueError("Invalid run source or identifier.")
    if source=="flowjo" and (not workspace or not flowjo_version or not flowjo_version.strip()):
        raise ValueError("A real FlowJo run requires a saved workspace and version.")
    workspace_digest=sha256(workspace) if workspace else None
    manifest_digest,export_digest,config_digest=sha256(manifest),sha256(export),sha256(config_path)
    samples={}; cohorts={}; animals=set(); sample_ids=set(); tissues=set()
    for r in read_csv(manifest,MANIFEST_FIELDS):
        fcs_path=manifest.parent/r["fcs_file"]
        fname=fcs_path.name
        if fname in samples or r["mouse_id"] in animals or r["sample_id"] in sample_ids:
            raise ValueError("Duplicate acquisition, mouse or sample ID; one sample per mouse is required.")
        if r["sex"] not in ("F","M","U"):
            raise ValueError("Sex must be F, M or U (unknown).")
        week=int_count(r["week"])
        cohort=(r["genotype"],r["diet"],week)
        if r["cohort_id"] in cohorts and cohorts[r["cohort_id"]]!=cohort:
            raise ValueError("Inconsistent cohort metadata.")
        cohorts[r["cohort_id"]]=cohort
        tissues.add(r["tissue"])
        meta=read_text(fcs_path)
        samples[fname]=(r,int_count(meta["$TOT"]),sha256(fcs_path))
        animals.add(r["mouse_id"]);sample_ids.add(r["sample_id"])
    if not samples:
        raise ValueError("Manifest is empty.")
    if len(tissues)!=1:
        raise ValueError("One tissue type is supported per analysis run.")
    if len(set(cohorts.values()))!=len(cohorts):
        raise ValueError("Use one cohort per genotype/diet/week combination.")
    counts={}
    gate_list=cfg["gates"]
    for row in read_csv(export,[cfg["sample_column"]]+[g["column"] for g in gate_list]):
        fname=row[cfg["sample_column"]]
        if fname not in samples or fname in counts:
            raise ValueError(f"Unexpected or duplicated FlowJo sample key: {fname}")
        values={g["id"]:int_count(row[g["column"]]) for g in gate_list}
        if values["events"]!=samples[fname][1]:
            raise ValueError(f"{fname}: root events do not match FCS $TOT.")
        for g in gate_list:
            if g["parent"] and values[g["id"]]>values[g["parent"]]:
                raise ValueError(f"{fname}: {g['id']} count exceeds its parent.")
        for parent,children,exact in [("myeloid",["neutrophils","non_neutrophils"],True),
                  ("non_neutrophils",["monocytes","macrophages"],False),
                  ("t_cells",["cd4","cd8"],False),("cd45",["myeloid","t_cells","b_cells"],False)]:
            if all(k in values for k in [parent,*children]):
                subtotal=sum(values[k] for k in children)
                if subtotal>values[parent] or (exact and subtotal!=values[parent]):
                    raise ValueError(f"{fname}: inconsistent mutually exclusive gates under {parent}.")
        counts[fname]=values
    if set(counts)!=set(samples):
        raise ValueError(f"Missing FlowJo rows: {sorted(set(samples)-set(counts))}")
    if (manifest_digest,export_digest,config_digest)!=(sha256(manifest),sha256(export),sha256(config_path)):
        raise ValueError("Input changed during import.")
    qc=cfg["qc"]
    with db:
        db.execute("INSERT INTO analysis_run VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (run_id,source,cfg["panel_id"],flowjo_version,export_digest,manifest_digest,config_digest,workspace_digest,
             qc["min_events"],qc["min_live_pct"],qc["min_cd45"]))
        db.executemany("INSERT INTO cohort VALUES (?,?,?,?)",[(k,*v) for k,v in cohorts.items()])
        db.executemany("INSERT INTO gate VALUES (?,?,?,?,?)",[(g["id"],g["parent"],g["label"],g["definition"],g["column"]) for g in gate_list])
        db.executemany("INSERT INTO endpoint VALUES (?,?,?,?)",[(e["id"],e["gate"],e["denominator"],e["label"]) for e in cfg["endpoints"]])
        for fname,(r,root,digest) in samples.items():
            db.execute("INSERT INTO animal VALUES (?,?,?)",(r["mouse_id"],r["cohort_id"],r["sex"]))
            db.execute("INSERT INTO sample VALUES (?,?,?)",(r["sample_id"],r["mouse_id"],r["tissue"]))
            db.execute("INSERT INTO acquisition VALUES (?,?,?,?)",(r["sample_id"],fname,digest,root))
            db.executemany("INSERT INTO gate_count VALUES (?,?,?,?)",[(run_id,r["sample_id"],k,v) for k,v in counts[fname].items()])


def connect(path):
    db=sqlite3.connect(path);db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def init_db(db):
    db.executescript((ROOT/"sql/schema.sql").read_text())
    db.executescript((ROOT/"sql/analysis.sql").read_text())


def rows(db,sql):
    return [dict(r) for r in db.execute(sql)]


def summarize(db):
    summary=rows(db,"SELECT * FROM cohort_summary ORDER BY endpoint_id,week,cohort_id")
    for r in summary:
        n,mean,ms=r["n_valid"],r["mean_pct"],r.pop("mean_square")
        r["sd_pct"]=math.sqrt(max(0,(ms-mean*mean)*n/(n-1))) if n>1 else None
    return summary


def write_csv(path,data):
    if not data:
        return
    # Escape formula-like text, while leaving real numeric fields numeric.
    def safe(v):
        return "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader()
        w.writerows({k:safe(v) for k,v in r.items()} for r in data)


def render_report(db,out,review=None):
    run=dict(db.execute("SELECT * FROM analysis_run").fetchone())
    qc=rows(db,"SELECT * FROM sample_qc ORDER BY week,mouse_id")
    mouse=rows(db,"SELECT * FROM mouse_endpoints ORDER BY endpoint_id,week,mouse_id")
    summary=summarize(db)
    progression=rows(db,"SELECT * FROM progression ORDER BY endpoint_id,week,cohort_id")
    gates=rows(db,"SELECT * FROM gate_frequencies ORDER BY sample_id,gate_id")
    acquisitions=rows(db,"SELECT * FROM acquisition ORDER BY sample_id")
    for filename,data in [("sample_qc.csv",qc),("mouse_endpoints.csv",mouse),("cohort_summary.csv",summary),
                          ("progression.csv",progression),("gate_frequencies.csv",gates),("acquisition_manifest.csv",acquisitions)]:
        write_csv(out/filename,data)
    (out/"provenance.json").write_text(json.dumps(run,indent=2)+"\n")
    esc=lambda v:html.escape(str(v))
    fmt=lambda v:"—" if v is None else f"{v:.2f}"
    ex=[q for q in qc if q["qc_status"]=="EXCLUDE"]
    total=len(qc);passed=total-len(ex)
    selected=([r["endpoint_id"] for r in rows(db,"SELECT endpoint_id FROM endpoint ORDER BY endpoint_id")] if review is not None else ["macrophage_fraction","ly6chi_fraction","leukocyte_fraction","monocyte_fraction"])
    blocks=[]
    for endpoint in selected:
        result=[r for r in summary if r["endpoint_id"]==endpoint]
        if not result: continue
        bars=[]
        for r in result:
            v=r["mean_pct"];width=0 if v is None else min(100,max(0,v))
            bars.append(f'<div class="barrow"><span>{esc(r["cohort_id"])} · {r["week"]} wk (n={r["n_valid"]})</span><div class="track"><div style="width:{width:.3f}%"></div></div><b>{fmt(v)}%</b></div>')
        blocks.append(f'<article><h3>{esc(result[0]["label"])}</h3>{"".join(bars)}</article>')
    summary_rows="".join(f'<tr><td>{esc(r["label"])}</td><td>{esc(r["cohort_id"])} · {r["week"]} wk</td><td>{r["n_valid"]}/{r["n_total"]}</td><td>{fmt(r["mean_pct"])}</td><td>{fmt(r["sd_pct"])}</td><td>{fmt(r["min_pct"])} – {fmt(r["max_pct"])}</td></tr>' for r in summary)
    qc_rows="".join(f'<tr><td>{esc(q["mouse_id"])}</td><td>{q["raw_events"]}</td><td>{fmt(q["viability_pct"])}</td><td>{q["cd45_events"]}</td><td class="{("pass" if q["qc_status"]=="PASS" else "fail")}">{q["qc_status"]}</td><td>{esc(", ".join(k for k in ("low_event_count","low_viability","low_cd45") if q[k]) or "—")}</td></tr>' for q in qc)
    changes="".join(f'<tr><td>{esc(r["label"])}</td><td>{esc(r["cohort_id"])} · {r["week"]} wk</td><td>{fmt(r["baseline_pct"])}</td><td>{fmt(r["mean_pct"])}</td><td>{fmt(r["change_pp"])}</td></tr>' for r in progression)
    meta="".join(f'<dt>{esc(k)}</dt><dd>{esc(v if v is not None else "Not applicable")}</dd>' for k,v in run.items())
    source_note=("Synthetic demonstration — generated FCS files and simulated gate counts, not an actual FlowJo analysis."
                 if run["source"]=="synthetic_demo" else "FlowJo-exported counts; report does not independently verify gating quality.")
    review_section="" if review is None else f'<h2>Study and QC review</h2><dl><dt>Study title</dt><dd>{esc(review["study_title"])}</dd><dt>Research question</dt><dd>{esc(review["research_question"] or "Not specified")}</dd><dt>QC review</dt><dd>Operator confirmed review; exclusions retained as configured.</dd><dt>Notes</dt><dd>{esc(review["review_notes"] or "No additional notes")}</dd></dl>'
    report=f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Aortic immune profiling · analysis report</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f7;font:14px system-ui,sans-serif;color:#19313d}}main{{max-width:1100px;margin:auto;padding:35px 24px}}header{{border-bottom:3px solid #226b67;padding:0 0 20px;margin-bottom:24px}}h1{{font-size:35px;letter-spacing:-1.4px;margin:0 0 7px}}h2{{margin:30px 0 12px;letter-spacing:-.5px}}h3{{margin:0 0 15px;font-size:15px}}p{{line-height:1.6;color:#49616b}}.note{{background:#fff5df;border-left:4px solid #bd8138;padding:14px;margin:16px 0}}.metrics,.charts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px}}.charts{{grid-template-columns:repeat(auto-fit,minmax(340px,1fr))}}article,.metric{{padding:18px;background:white;border:1px solid #d6e1e1;border-radius:8px}}.metric b{{font-size:32px;display:block;color:#226b67}}.barrow{{display:grid;grid-template-columns:130px minmax(70px,1fr) 66px;gap:9px;align-items:center;margin:12px 0;font-size:11px}}.track{{height:12px;background:#e7efee;border-radius:4px;overflow:hidden}}.track div{{height:100%;background:#226b67;border-radius:4px}}.scroll{{overflow:auto;background:white;border:1px solid #d6e1e1;border-radius:8px}}table{{border-collapse:collapse;width:100%;font-size:12px;white-space:nowrap}}th,td{{padding:10px 13px;border-bottom:1px solid #e0e8e8;text-align:left}}th{{background:#e7efee}}.pass{{color:#216046;font-weight:700}}.fail{{color:#ad591e;font-weight:700}}.downloads{{display:flex;flex-wrap:wrap;gap:10px}}a{{color:#226b67}}dl{{display:grid;grid-template-columns:150px minmax(0,1fr);gap:8px 15px;background:white;padding:17px;border:1px solid #d6e1e1}}dd{{margin:0;overflow-wrap:anywhere}}dt{{font-weight:600}}footer{{margin-top:32px;color:#647880}}@media print{{body{{background:white}}main{{max-width:none;padding:0}}article{{break-inside:avoid}}h2{{break-after:avoid}}tr{{break-inside:avoid}}}}@media(max-width:480px){{.charts{{grid-template-columns:1fr}}.barrow{{grid-template-columns:100px minmax(55px,1fr) 55px}}h1{{font-size:26px}}main{{padding:20px 12px}}}}
</style></head><body><main><header><p>FLOW CYTOMETRY / ATHEROSCLEROSIS</p><h1>Aortic immune profiling</h1><p>Analysis run {esc(run["run_id"])} · {esc(run["panel_id"])} · Mouse-level descriptive analysis</p></header>
<p class="note"><strong>{esc(source_note)}</strong> This report describes cell composition in aortic digests, not lesion volume or proof of disease progression.</p>
<div class="metrics"><div class="metric">Animals / samples<b>{total}</b></div><div class="metric">Passed QC<b>{passed}</b></div><div class="metric">Excluded by QC<b>{len(ex)}</b></div><div class="metric">Cohorts<b>{len(set(q["cohort_id"] for q in qc))}</b></div></div>
<h2>Immune composition by cohort</h2><p>Bars represent mean percentages of the named denominator; full scale is 0–100%. Cohort means weight each QC-passing mouse equally. Sample counts are shown per endpoint.</p><div class="charts">{"".join(blocks)}</div>
<h2>Cohort summary</h2><p>Sample SD (n−1); no inferential tests or claims of causation. Undefined ratios (zero denominator) are not included in means.</p><div class="scroll"><table><thead><tr><th>Endpoint</th><th>Cohort</th><th>Valid / total</th><th>Mean %</th><th>SD</th><th>Range %</th></tr></thead><tbody>{summary_rows}</tbody></table></div>
<h2>Change relative to earliest stage</h2><p>Percentage-point differences relative to the earliest cohort within the same genotype and diet; cross-sectional comparison, not a longitudinal trajectory.</p><div class="scroll"><table><thead><tr><th>Endpoint</th><th>Cohort</th><th>Baseline %</th><th>Mean %</th><th>Change (pp)</th></tr></thead><tbody>{changes}</tbody></table></div>
<h2>Quality control</h2><p>Illustrative configured thresholds: raw events ≥ {run["min_events"]}; viable singlets ≥ {run["min_live_pct"]}%; CD45+ events ≥ {run["min_cd45"]}. Flagged samples remain visible but are excluded from summaries.</p><div class="scroll"><table><thead><tr><th>Mouse</th><th>Raw events</th><th>Viable singlets %</th><th>CD45+ events</th><th>QC</th><th>Reason</th></tr></thead><tbody>{qc_rows}</tbody></table></div>
<h2>Data exports</h2><div class="downloads">{''.join(f'<a href="{n}">{n}</a>' for n in ("sample_qc.csv","mouse_endpoints.csv","cohort_summary.csv","progression.csv","gate_frequencies.csv","acquisition_manifest.csv","provenance.json"))}</div>
{review_section}<h2>Run provenance</h2><dl>{meta}</dl><footer>Research data processing prototype · not a validated assay, instrument workflow or GMP system.</footer></main></body></html>"""
    (out/"report.html").write_text(report,encoding="utf-8")
    return {"samples":total,"passed":passed,"excluded":len(ex),"endpoints":len(set(r["endpoint_id"] for r in summary))}


def run_pipeline(out,manifest,export,config_path,source,run_id,workspace=None,flowjo_version=None):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    db_path=out/"analysis.sqlite3"
    if db_path.exists():
        raise ValueError("Output database already exists; choose a new output folder.")
    pending=out/"analysis.pending.sqlite3"
    if pending.exists():
        raise ValueError("Pending database already exists; choose a new output folder.")
    try:
        with closing(connect(pending)) as db:
            init_db(db)
            import_run(db,manifest,export,config_path,source,run_id,workspace,flowjo_version)
            report=render_report(db,out)
        pending.rename(db_path)
    finally:
        if pending.exists(): pending.unlink()
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="command",required=True)
    demo=sub.add_parser("demo",help="Generate synthetic FCS and counts; build report")
    demo.add_argument("--out",type=Path,default=Path("build"))
    real=sub.add_parser("import",help="Import a real FlowJo Table Editor CSV")
    for parser in (demo,real):
        parser.add_argument("--config",type=Path,default=DEFAULT_CONFIG)
    real.add_argument("--out",type=Path,required=True)
    real.add_argument("--manifest",type=Path,required=True)
    real.add_argument("--export",type=Path,required=True)
    real.add_argument("--workspace",type=Path,required=True)
    real.add_argument("--flowjo-version",required=True)
    real.add_argument("--run-id",required=True)
    args=p.parse_args()
    try:
        if (args.out/"analysis.sqlite3").exists(): raise ValueError("Choose a fresh output directory.")
        if args.command=="demo":
            manifest,export=generate(args.out/"source",config_for(args.config))
            result=run_pipeline(args.out,manifest,export,args.config,"synthetic_demo","DEMO-001")
        else:
            result=run_pipeline(args.out,args.manifest,args.export,args.config,"flowjo",args.run_id,args.workspace,args.flowjo_version)
        print(json.dumps(result,indent=2));print(f"Report: {args.out/'report.html'}")
    except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
        p.exit(1,f"Pipeline failed: {exc}\n")


if __name__=="__main__":
    main()
