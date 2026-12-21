# Atherosclerosis FACS Reporting Pipeline

Reproducible flow-cytometry data engineering for a fictional murine atherosclerosis study: FCS acquisition, FlowJo-mediated gating, relational SQL analysis, sample-level QC and final reporting.

## Guided research workbench

Launch the original browser-based interface locally with Python 3.10+. There are no external Python packages or online services required.

```bash
python app.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Use `python app.py --port 8080` if the default port is in use.

The workbench guides you through six stages:

1. **Study setup** — choose the synthetic demonstration or reviewed FlowJo import, record study title, run ID and research question.
2. **Cell populations** — select any of ten predefined endpoints: leukocytes, myeloid-enriched cells, macrophages, monocytes, Ly6C-high monocytes, neutrophils, total T cells, CD4 T cells, CD8 T cells and B cells. Choose an ancestor denominator. Parent gates and the gates needed for QC are retained automatically; other unselected gates are omitted from the count export and analysis.
3. **FlowJo preparation** — inspect the gating hierarchy and required marker set; download a count-table header template. For real data, match the actual export column names and confirm that compensation, gating and event-count export have been reviewed in FlowJo.
4. **Data inputs** — generate the fixed fictional cohort or select the manifest, FCS files, FlowJo count CSV and workspace. Download a blank manifest template if needed. The original manifest is stored alongside a normalized local-path copy; its checksum is preserved.
5. **Quality control** — configure illustrative event, viability and CD45 thresholds; run the SQL pipeline; review every sample's explicit QC flags and reasons.
6. **Final report** — review mouse-weighted cohort means, sample SDs and stage contrasts. Acknowledge QC review, add notes, open the HTML report or download a ZIP with the database, selected panel configuration, CSVs and provenance.

A run is stored under `build/workbench/<run-token>/` on the computer running the application. Use `--runs PATH` for a different local workspace. The report bundle excludes raw FCS data and FlowJo workspaces. The raw inputs stay in the local run directory, which should be protected according to the study's data-governance requirements. The browser uploads files only to the local server; the combined request limit is 128 MiB. Use the command-line importer for larger files. The UI does not launch FlowJo, certify gating, or infer cell identity. Review acknowledgements are not regulated electronic signatures. There is no multi-user authentication or authorisation; the server binds to loopback only and is not designed to be exposed to a network. For custom markers/gating beyond the predefined panel, use and adapt the JSON configuration through the command-line pipeline.

## Command-line quick start

Python 3.10+; standard library only.

```bash
python pipeline.py demo --out build
python -m unittest discover -v
```

Open `build/report.html` in a browser. The command creates 18 synthetic FCS 3.1 files in `build/source/raw/`, their matching manifest and synthetic count table, a SQLite database, an HTML report and six analytical/provenance CSV files plus JSON. Use a fresh output folder for another run.

[Example report (HTML)](examples/report.html) · [Cohort summary](examples/cohort_summary.csv) · [QC results](examples/sample_qc.csv) · [Mouse-level results](examples/mouse_endpoints.csv)

**Demonstration data:** the bundled example is simulated, including the gating statistics. It is not a FlowJo-generated export or an experiment. The demo generator writes idealized fluorescent signals and applies transparent toy masks to them; it does not simulate compensation, instrument noise realistically or validate real gates. Raw binary FCS and SQLite files are reproducibly generated instead of committed.

## Study question

How does the composition of aortic immune cells differ across fictional 4-, 8- and 16-week Western-diet Ldlr−/− cohorts?

- Six different mice per stage (three female, three male), one aortic lesion-enriched digest and one acquisition per mouse. One tissue type and one cohort per genotype/diet/week combination are supported per run.
- The unit of analysis is the mouse, not a cell or event; these are independent terminal cohorts, not repeated observations.
- Frequencies measure cell composition in a digest. They are not absolute cell counts per aorta, direct plaque area or proof of lesion progression. Absolute abundance requires validated counting and tissue normalization; disease progression also needs independent lesion burden/histology.
- No actual animal experiment, patient data, or laboratory data is included.

## Workflow

```mermaid
flowchart LR
 A[Raw FCS] --> B[FlowJo workspace]
 B --> C[Table Editor CSV: gate counts]
 D[Mouse and sample manifest] --> E[Python ETL and validation]
 A --> E
 C --> E
 F[Panel and QC configuration] --> E
 B -->|Saved workspace hash| E
 E --> G[(SQLite)]
 G --> H[SQL QC and mouse endpoints]
 H --> I[SQL cohort summaries and contrasts]
 I --> J[HTML report and CSV files]
```

## Conceptual marker panel

The panel is an illustrative gating design, inspired by aortic immune phenotyping literature. It is not an instrument-specific fluorochrome assignment. Real panel construction requires compatibility with the cytometer, validated antibody reagents, appropriate controls and compensation or unmixing.

| Marker | Purpose |
|---|---|
| FSC-A, FSC-H, SSC-A | Debris and singlet discrimination |
| Viability | Exclude nonviable events |
| CD45 | Leukocytes |
| CD11b | Myeloid-enriched lineage |
| Ly6G | Neutrophil gate |
| CD115, Ly6C | Monocytes and Ly6C-high subset |
| F4/80, CD64 | Macrophage-enriched phenotype |
| CD3, CD4, CD8 | T-cell identification and subsets |
| CD19, NK1.1 | B-cell gate and lineage exclusion |

```mermaid
flowchart TD
  E[All events] --> C[Cells]
  C --> S[Singlets]
  S --> L[Live]
  L --> W[CD45+]
  W --> M[CD11b+ lineage-negative]
  M --> N[Ly6G+ neutrophils]
  M --> NN[Ly6G−]
  NN --> MON[CD115+ F4/80 low CD64 low monocytes]
  MON --> HI[Ly6C-high]
  NN --> MAC[F4/80 high CD64+ macrophage-enriched]
  W --> T[CD3+ T cells]
  T --> CD4[CD4+ CD8−]
  T --> CD8[CD8+ CD4−]
  W --> B[CD3− CD19+ B cells]
```

These are operational gates, not definitive cell identity or activation-state assignments. In particular, no M1/M2 or plaque localization conclusions are inferred. Review the complete gate and endpoint definitions in [config/panel.json](config/panel.json).

## Use FlowJo with real files

1. Make a manifest with the columns in [examples/manifest.csv](examples/manifest.csv). Record the cohort, genotype, diet, timepoint, unique mouse and sample, tissue, sex and FCS file path. File paths are relative to the manifest. Use unique basenames; the export sample key must match the FCS basename exactly. The committed demo manifest references files regenerated by the demo command.
2. Import the FCS files into FlowJo. Perform instrument-specific spillover compensation/unmixing, transformations, appropriate controls and gate review in FlowJo; record these decisions in the workspace. Set up the hierarchy corresponding to the configuration (or adapt the configuration to the reviewed hierarchy).
3. In the Table Editor, add one sample-name column and the **Count** statistic for every required gate, including total acquired events. Export a wide CSV with one row per sample; do not export percentages instead of counts. Exact aliases are in the configuration. Rename exported columns or edit the JSON column mappings to match the actual FlowJo export. Use whole numeric counts without thousands separators. The synthetic fixture [examples/synthetic_gate_counts.csv](examples/synthetic_gate_counts.csv) demonstrates the expected shape, not the default software format.
4. Save the FlowJo workspace and preserve the export. Run:

```bash
python pipeline.py import \
  --manifest data/manifest.csv \
  --export data/flowjo-counts.csv \
  --workspace data/analysis.wsp \
  --flowjo-version YOUR_VERSION \
  --run-id STUDY-001 \
  --out results-study-001
```

The import requires FCS 3.0/3.1 list-mode files with a single dataset and accessible primary TEXT metadata. The metadata reader is intentionally minimal; other FCS variants require a more complete reader. Real import preserves the workspace, export, manifest, config and FCS file SHA-256 fingerprints. It does not launch FlowJo, produce a workspace, independently verify compensation/gating correctness, or certify the export's provenance. Review and approve those steps separately.

## SQL data model

```mermaid
erDiagram
 COHORT ||--o{ ANIMAL : contains
 ANIMAL ||--|| SAMPLE : provides
 SAMPLE ||--|| ACQUISITION : measured_as
 ACQUISITION ||--o{ GATE_COUNT : contributes
 ANALYSIS_RUN ||--o{ GATE_COUNT : imports
 GATE ||--o{ GATE_COUNT : defines
 GATE ||--o{ GATE : parent
 GATE ||--o{ ENDPOINT : numerator
 GATE ||--o{ ENDPOINT : denominator
```

**Eight relational tables.** Unique keys and foreign keys prevent orphaned counts and duplicate animal/sample records. Counts are stored in long form rather than one column per population. Denominators are explicit and must be ancestors of the numerator. Each output database contains one run: a fresh directory is required for a new analysis.

SQL views sort and aggregate the analytical data:

| View | Purpose |
|---|---|
| `gate_frequencies` | Event count and percent of immediate parent |
| `sample_qc` | Configured checks; excluded samples remain visible |
| `mouse_endpoints` | Per-mouse numerator, denominator and frequency |
| `cohort_summary` | Mean, mean square, min/max and number of valid mice |
| `progression` | Percentage-point difference from earliest stage for the same genotype/diet (window function) |

Example query in a SQLite client:

```sql
SELECT cohort_id, week, n_valid, ROUND(mean_pct, 2) AS mean_macrophage_pct
FROM cohort_summary
WHERE endpoint_id = 'macrophage_fraction'
ORDER BY week;
```

The report computes sample standard deviations from the SQL summary moments. It does not perform significance testing or make claims of causation; a real inferential analysis should prespecify contrasts, account for sex and batch where appropriate, and handle multiple comparisons.

## Data validation

- All required export headers and samples are present; no duplicate sample or animal keys. Mixed tissue types and duplicate cohort-stage definitions are rejected.
- The total event statistic must equal the raw FCS `$TOT`.
- Gate counts must be finite nonnegative integers, never larger than their parent. Mutually exclusive gates cannot exceed their common parent; exhaustive Ly6G split must sum to the parent.
- Configured QC thresholds are **illustrative only**: ≥1,000 raw events, ≥65% viable singlets and ≥100 CD45+ events.
- Zero denominators yield NULL instead of artificial zeros. Technical failures stay in QC and mouse-level exports but are excluded from cohort means.
- File fingerprints and source type are retained. Imports are transactional; a rejected import does not create a usable final database.

## Output

| File | Contents |
|---|---|
| `report.html` | Standalone print-friendly report, group means, SD, stage contrasts, QC and provenance |
| `cohort_summary.csv` | Descriptive summary by cohort and endpoint |
| `mouse_endpoints.csv` | Individual mouse frequencies and denominator counts |
| `progression.csv` | Descriptive stage differences (percentage points) |
| `sample_qc.csv` | Explicit pass/exclude status and reasons |
| `gate_frequencies.csv` | Parent-normalized gate frequencies |
| `acquisition_manifest.csv` | FCS names, event counts and hashes |
| `provenance.json` | Source type, configuration, export and workspace fingerprints |
| `analysis.sqlite3` | All relational tables and SQL views |

The example result contains 18 mice, 16 QC passes and two intentional exclusions. With eight endpoints, the resulting 144 mouse-level endpoint records and 24 cohort-endpoint summaries are available for review. Raw event counts are instrument acquisition counts, not absolute numbers of tissue cells.

## References

- FlowJo documentation: [Table Editor](https://docs.flowjo.com/flowjo/tabular-reports/), [Statistics in Tables](https://docs.flowjo.com/flowjo/tabular-reports/te-columninfo/te-statistics/), [Export Options](https://docs.flowjo.com/flowjo/tabular-reports/te-export/).
- *Inhibition of macrophage proliferation dominates plaque regression in response to cholesterol lowering*. [Open-access article](https://pmc.ncbi.nlm.nih.gov/articles/PMC7725697/). Example of murine aortic monocyte immunophenotyping.
- ISAC FCS 3.1 [Data File Standard for Flow Cytometry](https://flowcytometry.gwu.edu/sites/g/files/zaskib311/files/2021-11/Data%20File%20Standard%20for%20Flow%20Cytometry%281%29.pdf).

This repository is a research-data engineering demonstration, not a validated laboratory system. No production, confidential or identifiable research data should be uploaded without authorization.
