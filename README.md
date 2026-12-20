# Evidence-linked scientific figures

**Runtime:** Python 3.10+, standard library SQLite, Matplotlib (Agg), and
optional jsonschema for full validation (common schema constraints are checked offline without it). Uses supplied
runtime tools; no network or downloads. Entry point is run.py. The authoring
package includes only text and small synthetic example metadata.

Inspect actual files first. Paths in plan source objects are relative to the
directory of case.json and may not escape it. Read-only SQL filters are explicit.
The runner does not infer cleaning or output field semantics from names.

Minimal plan shape (synthetic field names, not a formal case):

```json
{
  "source": {"path": "synthetic.csv"},
  "plots": [
    {"id": "main", "kind": "scatter", "x": "input", "y": "response",
     "group": "cohort", "xlabel": "Input (mm)", "ylabel": "Response (N)",
     "title": "Response by cohort", "width_mm": 120, "dpi": 300}
  ],
  "result_fields": {"plot_evidence": {"$from": "figures/main"}}
}
```

Provide a real case.json with the output contract. Use
`python run.py inspect --case /input/case.json` to see the actual case.
`python run.py build --case /input/case.json --plan /app/work/plan.json --out /app/output`
builds the actual files; nonzero exit denotes a partial/failed/missing case and
does not mean useful partial artifacts are absent. Inspect contract_check.json
for unbound fields and schema problems. The plan may use a named `sources`
object and plot `source` keys in place of the single-source shortcut.
Each explicit result field can be a literal read from evidence or a nested
object with `$from` references into sources, figures and changes. Do not put
a prewritten answer in any source or plan. Status defaults are ok, partial,
failed and missing_input, or case-specific values via status_values.

**Outputs:** result.json, contract_check.json, analysis.json, real figures and
figure-level mapping, source_snapshots, manifest.json and the actual scripts.
Open rendered images and check the original case constraints; a valid JSON
shape alone does not prove a scientific result. `python run.py verify --out
/app/output` reopens files and reports changed bytes or missing figure references. It does not
substitute for a comparison against the original input. Restrict the supplied
data to materials the current case permits; do not include account information.

Not a test for causal claims, arbitrary raw data formats, or official hidden
score. If renderer styles or an unusual statistical analysis do not match the
case, run an explicit case-specific script and describe the actual scope.
Run the synthetic example from the submission directory:
```sh
python run.py build --case example/case.json --plan example/plan.json --out demo-out
python run.py verify --out demo-out
```
The expected interface shape (not official results) has case_id
synthetic-interface-demo, status ok on a working renderer and plot_evidence
referencing the scatter export. For a clean republish from staged source
snapshots, use the copied scripts and replay_plan.json:
```sh
python demo-out/reproduce/run.py build --case demo-out/case_snapshot.json --plan demo-out/replay_plan.json --out demo-replay
```
Built-in histograms use linear axes and up to four series; facet or use a
case-specific reproducible script for log binning. Raster safety cap: 36 MP.

Use a new empty output directory on each run. For multiple sources set each
plot source or choose default_source; replay records the effective choice.


### Uncertainty, labels, and partial results

A mean bar supports `"uncertainty":"sd"`, `"sem"` or `"ci95"`.
`ci95` uses SciPy for a two-sided Student t confidence interval, for independent
observations with an approximately normal mean sampling distribution. Do not use
it for paired, clustered, or otherwise dependent observations without a matching
case-specific analysis. With fewer than two observations no interval is drawn.
Other plot types reject explicit interval requests rather than silently ignoring
them. Box-plot records include displayed whisker endpoints and outlier row IDs.

The figure, caption and computed metadata use the same axis labels. Nonblank
category whitespace is preserved; normalize categories only by a declared
cleanup rule. Format labels explicitly if their displayed forms are ambiguous.
A malformed plot does not prevent independent sibling plots; a failed source
load still needs correction before plots using that input can be built.

Use explicit artifact fields like `figure_path`, `caption_file` and `files`.
An ordinary text value ending in a filename suffix is not evidence of a file.
Review custom contract fields for existence by opening the referenced artifacts.
`verify` cross-checks manifest membership, required records, paths and digests.
