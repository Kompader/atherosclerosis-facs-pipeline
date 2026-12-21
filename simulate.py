"""Deterministic synthetic FCS and FlowJo-compatible-shaped count-table fixtures.

The fixture table is NOT a FlowJo export. The pure Python masks operate on
idealized channels without spillover solely to make the demo reproducible.
"""
import csv
import random
from pathlib import Path
from fcs import write_fixture

MANIFEST_FIELDS = ["cohort_id","genotype","diet","week","mouse_id","sex","sample_id","tissue","fcs_file"]

MARKERS = {
    "macro":{"CD45","CD11b","F4/80","CD64"},
    "mono_hi":{"CD45","CD11b","CD115","Ly6C"},
    "mono_lo":{"CD45","CD11b","CD115"},
    "neut":{"CD45","CD11b","Ly6G"},
    "cd4":{"CD45","CD3","CD4"},
    "cd8":{"CD45","CD3","CD8"},
    "b":{"CD45","CD19"},
    "nk":{"CD45","NK1.1"},
    "other":{"CD45"},
    "stromal":set(),
}
CLASSES=list(MARKERS)


def events_for(rng,channels,week,index):
    n=650 if week==16 and index==6 else rng.randint(2500,3300)
    # Explicit simulation assumptions, not fitted biological estimates.
    stage={4:0,8:1,16:2}[week]
    immune_share=max(.22,min(.7,.35+.09*stage+rng.uniform(-.08,.08)))
    macro_share=.21+.07*stage+rng.uniform(-.05,.05)
    monohi=.06+.035*stage+rng.uniform(-.02,.02)
    fixed=[macro_share,monohi,.09,.08,.14-.025*stage,.10-.018*stage,.14-.03*stage,.08]
    weights=[immune_share*v for v in fixed]+[immune_share*(1-sum(fixed)),1-immune_share]
    events=[]
    for _ in range(n):
        cls=rng.choices(CLASSES,weights=weights,k=1)[0]
        debris=rng.random()<.09
        doublet=rng.random()<.07
        dead=rng.random()<(.52 if week==4 and index==6 else .12)
        fsc=max(100,rng.gauss(9000 if debris else 65000,2000 if debris else 11000))
        row={"FSC-A":fsc,"FSC-H":fsc*rng.uniform(.47,.62) if doublet else fsc*rng.uniform(.92,1.08),
             "SSC-A":max(100,rng.gauss(3500 if debris else 29000,1800 if debris else 7000))}
        for ch in channels[3:]:
            positive=dead if ch=="Viability" else ch in MARKERS[cls]
            row[ch]=max(0,rng.gauss(25000 if positive else 600,2700 if positive else 200))
        events.append(tuple(row[k] for k in channels))
    return events


def fixture_counts(events,channels):
    """Toy thresholds for synthetic values only, intentionally not a real gating strategy."""
    ids=["events","cells","singlets","live","cd45","myeloid","neutrophils","non_neutrophils","monocytes","ly6chi","macrophages","t_cells","cd4","cd8","b_cells"]
    counts=dict.fromkeys(ids,0)
    for event in events:
        v=dict(zip(channels,event)); pos=lambda name:v[name]>10000
        flags={}
        flags["events"]=True
        flags["cells"]=v["FSC-A"]>18000 and v["SSC-A"]>7000
        flags["singlets"]=flags["cells"] and .85<v["FSC-H"]/v["FSC-A"]<1.15
        flags["live"]=flags["singlets"] and not pos("Viability")
        flags["cd45"]=flags["live"] and pos("CD45")
        flags["myeloid"]=flags["cd45"] and pos("CD11b") and not any(pos(x) for x in ("CD3","CD19","NK1.1"))
        flags["neutrophils"]=flags["myeloid"] and pos("Ly6G")
        flags["non_neutrophils"]=flags["myeloid"] and not pos("Ly6G")
        flags["monocytes"]=flags["non_neutrophils"] and pos("CD115") and not pos("F4/80") and not pos("CD64")
        flags["ly6chi"]=flags["monocytes"] and pos("Ly6C")
        flags["macrophages"]=flags["non_neutrophils"] and pos("F4/80") and pos("CD64")
        flags["t_cells"]=flags["cd45"] and pos("CD3")
        flags["cd4"]=flags["t_cells"] and pos("CD4") and not pos("CD8")
        flags["cd8"]=flags["t_cells"] and pos("CD8") and not pos("CD4")
        flags["b_cells"]=flags["cd45"] and not pos("CD3") and pos("CD19")
        for gate,matched in flags.items():
            counts[gate]+=int(matched)
    return counts


def generate(directory,config,seed=20261221):
    directory=Path(directory); directory.mkdir(parents=True,exist_ok=True)
    raw=directory/"raw";raw.mkdir(exist_ok=True)
    rng=random.Random(seed)
    manifest,table=[],[]
    for week in (4,8,16):
        for index in range(1,7):
            name=f"W{week:02d}-M{index:02d}"
            filename=name+".fcs"
            events=events_for(rng,config["channels"],week,index)
            write_fixture(raw/filename,config["channels"],events)
            counts=fixture_counts(events,config["channels"])
            manifest.append(dict(zip(MANIFEST_FIELDS,[f"W{week:02d}","Ldlr-/-","Western diet",week,name,"F" if index%2 else "M",name+"-AO","aortic lesion-enriched digest",f"raw/{filename}"])))
            table.append({config["sample_column"]:filename,**{g["column"]:counts[g["id"]] for g in config["gates"]}})
    for path,fields,data in [(directory/"manifest.csv",MANIFEST_FIELDS,manifest),
          (directory/"synthetic_gate_counts.csv",[config["sample_column"]]+[g["column"] for g in config["gates"]],table)]:
        with path.open("w",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(data)
    return directory/"manifest.csv",directory/"synthetic_gate_counts.csv"
