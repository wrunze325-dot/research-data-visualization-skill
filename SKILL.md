---
name: evidence-linked-scientific-figures
description: Create verifiable scientific figures from supplied tabular or SQLite data, with explicit statistical definitions, accessible encodings, publication exports, and the case-specific output contract.
---

# Evidence-linked scientific figures

Use for data-driven scientific visualization, not invented data, causal claims,
or visual polish without source checks. Honor the actual case task, data
dictionary, methods and output fields over any generic example. Never derive a
schema, local path, value or result from the dataset name alone.

## Execute from a fresh evaluator case

1. Read the original case and task, including exact deliverables, populations,
   units, filters, grouping, and publication dimensions. Run:
   `python /skills/weekly-skill/run.py inspect --case /input/case.json`.
   For each relevant file run `python /skills/weekly-skill/run.py source /input/ACTUAL_FILE`
   (SQLite: first list actual tables, then add `--table ACTUAL_TABLE`).
   Do not re-download named datasets or assume headers, row counts or IDs.
2. Create `/app/work/plot-plan.json` using actual input file paths relative to
   `/input`, real field names and a figure plan that answers the question:
   - Continuous association: point positions, visible overplotting, no causal
     inference. Facet or use markers plus color if grouped.
   - Distribution: histogram with common explicit bins/range for comparisons,
     or grouped box with median/quartiles/whisker definition and group n.
   - Compare estimates: show the estimate, exact statistic, denominator,
     uncertainty definition and visibly distinguish unavailable uncertainty.
     For a mean bar, use uncertainty=sd, sem, or ci95 only if requested or
     scientifically appropriate; ci95 is a two-sided Student t interval.
     For matched/clustered or nonbar intervals use a case-specific script.
     For count/mean bars use a zero baseline; use dots for nonzero baselines.
   - Ordered trend: real numeric/date order, do not connect nominal groups or
     treat unknown dates as observations. Avoid dual axes and undocumented logs.
   Preserve legitimate replicate rows unless removal is requested and the rule
   and affected row references can be recorded. Count invalid/missing values by
   specific analysis panel, not by blanket deletion. Choose informative units,
   publication width, and title/caption the reader can understand independently.
3. Match the actual `output_contract`. Inspect its shape, required fields/type,
   filenames and expected dimensions. Put the specific fields in plan
   `result_fields`; bind actual evidence with `{"$from":"sources/primary"}` or
   `{"$from":"figures/main"}`. For computed evidence, execute the genuine
   computation on the staged input, persist a working script/table, and use
   its real values; do not claim outputs that were not made. If the contract
   uses different status literals, map actual states with `status_values`.
   Do not report an unknown field as success. See README for the plan.
4. Run:
   `python /skills/weekly-skill/run.py build --case /input/case.json --plan /app/work/plot-plan.json --out /app/output`.
   For a retry, use a fresh per-run folder under /app/work; review and move
   only accepted artifacts to /app/output, preserving correct relative paths.
   This attempts real figure exports, preserves hashed input snapshots and
   figure data, writes result.json, analysis.json, contract_check.json and
   manifest.json. Save honest partial work early. If a requested visualization,
   statistical method, source format or exact output schema is beyond the
   renderer, create a case-specific reproducible Python script using installed
   scientific tools, draw the actual figure, and amend result and evidence
   from the real artifacts. Do not substitute example estimates.
5. Open the actual PNG or render the PDF and check the smallest axis/legend
   and caption. Independently recompute a few plotted values and denominators
   from the original data. Check range, labels, legends, intervals, grayscale,
   export fidelity, and that every result path exists. Read `contract_check.json`;
   resolve schema errors and unresolved fields, never reclassify a failed
   export as success. Rerun `run.py verify --out /app/output` to detect changed
   bytes. If manually finalizing exact artifacts, regenerate the manifest using
   the same real-file hashing method. Return the actual deliverables, report
   unresolved limits explicitly, and keep outputs under `/app/output`.

Use local Python, SQLite and Matplotlib; no network required. Keep scientific
semantics and output naming under case control. Standard cases should take one
inspection pass, one run and one independent check, well within the runtime budget.