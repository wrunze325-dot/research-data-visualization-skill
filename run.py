"""Contract-driven entry point for reproducible scientific figures."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import sys

from data_core import inspect_source, load_source


def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def write(p, data):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False,
                              sort_keys=True, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for bs in iter(lambda: f.read(1 << 20), b""):
            h.update(bs)
    return h.hexdigest()


def within(root, relative):
    p = (root / relative).resolve()
    if not p.is_relative_to(root):
        raise ValueError(f"path outside declared root: {relative!r}")
    return p


def slug(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}", value):
        raise ValueError(f"invalid artifact id: {value!r}")
    return value


def id_of(c):
    return c.get("case_id", c.get("id"))


def contract_of(c):
    return c.get("output_contract")


def read_case(p):
    c = read(p)
    if not isinstance(c, dict):
        raise ValueError("case JSON root must be an object")
    spec = contract_of(c)
    if spec is None:
        for name in ("output_contract.json", "output-contract.json"):
            sidecar = within(p.parent, name)
            if sidecar.is_file():
                c["output_contract"] = read(sidecar)
                break
    elif isinstance(spec, str) and spec.lower().endswith(".json"):
        sidecar = within(p.parent, spec)
        if sidecar.is_file():
            c["output_contract"] = read(sidecar)
    return c


def schema_of(contract):
    if not isinstance(contract, dict):
        return None
    if any(k in contract for k in ("properties", "$schema", "$ref")):
        return contract
    for k in ("json_schema", "schema", "result_schema", "result_json",
              "result.json", "structured_result", "output_schema"):
        value = schema_of(contract.get(k))
        if value is not None:
            return value
    return None


def required_of(contract):
    s = schema_of(contract)
    if s is not None:
        return {k for k in s.get("required", []) if isinstance(k, str)}
    if isinstance(contract, dict):
        for k in ("required_fields", "required", "fields"):
            v = contract.get(k)
            if isinstance(v, dict):
                return {x for x, spec in v.items()
                        if not isinstance(spec, dict) or spec.get("required", True)}
            if isinstance(v, list):
                return required_of(v)
        for k in ("result_json", "result.json", "structured_result", "output_schema"):
            if k in contract:
                value = required_of(contract[k])
                if value:
                    return value
    if isinstance(contract, list):
        return {x if isinstance(x, str) else x.get("name", x.get("field"))
                for x in contract if isinstance(x, str) or
                (isinstance(x, dict) and x.get("required", True))} - {None}
    return set()


def describe(case_path):
    p = Path(case_path).resolve()
    c = read_case(p)
    files = []
    for f in sorted(p.parent.rglob("*")):
        if len(files) >= 250:
            break
        if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(p.parent):
            files.append({"path": f.relative_to(p.parent).as_posix(),
                          "bytes": f.stat().st_size})
    return {"case_id": id_of(c), "case": c, "available_files": files,
            "output_contract": contract_of(c)}


def value(template, context):
    if isinstance(template, list):
        return [value(x, context) for x in template]
    if isinstance(template, dict):
        if set(template) == {"$from"}:
            locator = template["$from"]
            if not isinstance(locator, str):
                raise ValueError("$from must be a slash-separated string")
            v = context
            for key in locator.split("/"):
                v = v[int(key)] if isinstance(v, list) else v[key]
            return v
        return {k: value(v, context) for k, v in template.items()}
    return template


def basic_schema_errors(obj, schema):
    """Check common JSON Schema keywords offline; flag unsupported assertions."""
    kinds = {"object": lambda x: isinstance(x, dict),
             "array": lambda x: isinstance(x, list),
             "string": lambda x: isinstance(x, str),
             "integer": lambda x: type(x) is int,
             "number": lambda x: type(x) in (int, float),
             "boolean": lambda x: isinstance(x, bool),
             "null": lambda x: x is None}
    supported = {"type", "enum", "const", "properties", "required", "items",
                 "additionalProperties", "title", "description", "examples",
                 "$schema", "$id", "$defs", "definitions", "$ref", "default",
                 "minItems", "maxItems", "minLength", "maxLength", "pattern",
                 "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}
    failures = []

    def walk(x, s, path, depth):
        def bad(msg):
            failures.append(f"{path}: {msg}")

        if depth > 100 or s is False:
            bad("invalid or excessive schema recursion")
            return
        if s is True:
            return
        if not isinstance(s, dict):
            bad("schema must be an object or boolean")
            return
        extras = set(s) - supported
        if extras:
            bad("full validation requires jsonschema for: " + ", ".join(sorted(extras)))
        if "$ref" in s:
            ref = s["$ref"]
            try:
                target = schema
                if ref != "#":
                    if not ref.startswith("#/"):
                        raise KeyError(ref)
                    for k in ref[2:].split("/"):
                        target = target[k.replace("~1", "/").replace("~0", "~")]
                walk(x, target, path, depth+1)
            except (KeyError, TypeError, AttributeError):
                bad("unavailable local schema reference")
        t = s.get("type")
        options = t if isinstance(t, list) else [t]
        if t is not None and not any(kinds.get(k, lambda x: False)(x) for k in options):
            bad(f"expected type {t}")
            return
        if ("const" in s and x != s["const"]) or ("enum" in s and x not in s["enum"]):
            bad("value not in supplied contract choices")
        if isinstance(x, dict):
            fields = s.get("properties", {})
            for k in s.get("required", []):
                if k not in x:
                    bad(f"missing property {k}")
            for k, v in x.items():
                walk(v, fields.get(k, s.get("additionalProperties", True)),
                     f"{path}/{k}", depth+1)
        if isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, s.get("items", True), f"{path}/{i}", depth+1)
            if not s.get("minItems", 0) <= len(x) <= s.get("maxItems", float("inf")):
                bad("array size outside bounds")
        if isinstance(x, str):
            if not s.get("minLength", 0) <= len(x) <= s.get("maxLength", float("inf")):
                bad("string length outside bounds")
            if "pattern" in s and not re.search(s["pattern"], x):
                bad("string does not match supplied pattern")
        if type(x) in (int, float):
            if x < s.get("minimum", float("-inf")) or x > s.get("maximum", float("inf")):
                bad("number outside bounds")
            if x <= s.get("exclusiveMinimum", float("-inf")) or x >= s.get("exclusiveMaximum", float("inf")):
                bad("number outside exclusive bounds")

    walk(obj, schema, "$", 0)
    return failures


def schema_errors(obj, s):
    if s is None:
        return []
    try:
        import jsonschema
    except ImportError:
        try:
            return basic_schema_errors(obj, s)
        except (KeyError, TypeError, ValueError, re.error) as e:
            return [f"cannot validate supplied schema: {e}"]
    try:
        def has_external_refs(node):
            if isinstance(node, dict):
                return any(
                    (k in ("$ref", "$dynamicRef", "$recursiveRef")
                     and isinstance(v, str) and not v.startswith("#"))
                    or has_external_refs(v) for k, v in node.items())
            if isinstance(node, list):
                return any(map(has_external_refs, node))
            return False
        if has_external_refs(s):
            return ["Schema refers to an external document; supply a self-contained schema"]
        cls = jsonschema.validators.validator_for(s)
        cls.check_schema(s)
        return [f"{'/'.join(map(str, e.absolute_path)) or '$'}: {e.message}"
                for e in cls(s).iter_errors(obj)]
    except Exception as e:
        return [f"cannot validate supplied schema: {type(e).__name__}: {e}"]


def result_payload(case, ctx, bindings=None, stage=None):
    ct = contract_of(case)
    required = required_of(ct)
    s = schema_of(ct)
    secondary = ctx.get("issues", [])
    status = stage or ("partial" if secondary else "ok")
    base = {
        "case_id": id_of(case), "status": status,
        "sources": ctx.get("sources", {}),
        "uncertainty": secondary, "change_records": ctx.get("changes", []),
    }
    specific = {}
    unresolved = []
    for name, template in (bindings or {}).items():
        if name in {"case_id", "status"}:
            # Protected fields reflect the actual case and execution, not plan text.
            continue
        try:
            specific[name] = value(template, ctx)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            unresolved.append(f"{name}: unresolved from generated evidence ({e})")
    data = dict(base, **specific)
    if s and s.get("additionalProperties") is False:
        data = {k: v for k, v in data.items() if k == "case_id" or k in s.get("properties", {})}
    for k in sorted(required - data.keys()):
        data[k] = None
        unresolved.append(f"{k}: no explicit binding to actual evidence")
    if ct is None:
        unresolved.append("case has no readable output_contract")
    if id_of(case) is None:
        unresolved.append("case has no case_id or id")
    if unresolved and status == "ok":
        status = "partial"
    if "status" in data:
        data["status"] = ctx.get("status_values", {}).get(status, status)
    if "uncertainty" in data and "uncertainty" not in specific:
        data["uncertainty"] = secondary + unresolved
    errors = schema_errors(data, s)
    if errors and status == "ok":
        status = "partial"
        if "status" in data:
            data["status"] = ctx.get("status_values", {}).get(status, status)
        errors = schema_errors(data, s)
    return data, {"status": status, "required": sorted(required),
                  "unresolved": unresolved, "schema_errors": errors}


def snapshot(src, dst):
    before = sha(src)
    shutil.copyfile(src, dst)
    after = sha(dst)
    if after != before or sha(src) != before:
        raise RuntimeError("source changed while snapshotting; retry from a stable input")
    return before


ARTIFACT_FIELDS = {"path", "file", "filename", "artifact", "artifact_path",
                   "figure_path", "output_file", "snapshot", "rows", "manifest_path",
                   "caption_file", "result_path", "mapping_path", "replay_path"}
ARTIFACT_COLLECTIONS = {"artifacts", "files", "output_files", "expected_files",
                        "figure_paths", "output_paths", "artifact_paths", "exports"}
TEXT_COLLECTIONS = {"uncertainty", "warnings", "errors", "read_audit",
                    "change_records", "captions", "description", "note", "notes"}


def output_references(obj, key=None, collection=False):
    """Check explicit file fields; arbitrary strings are not file references."""
    field = key.lower() if isinstance(key, str) else ""
    if field in TEXT_COLLECTIONS:
        return
    if isinstance(obj, dict):
        # A named artifact map may store direct path strings or lists.
        # A record instead carries explicit path fields and inert metadata.
        named_map = field in ARTIFACT_COLLECTIONS and not (
            set(obj) & {"path", "file", "filename", "artifact_path", "figure_path"}
        )
        for k, v in obj.items():
            direct = (named_map and isinstance(v, (str, list)) and
                      k not in {"label", "note", "name", "role", "format", "sha256", "checksum"})
            yield from output_references(v, k, direct)
    elif isinstance(obj, list):
        explicit = collection or field in ARTIFACT_COLLECTIONS
        for v in obj:
            yield from output_references(v, key, explicit)
    elif isinstance(obj, str) and not obj.startswith(("http://", "https://", "doi:")):
        # Figure/chart can also be a logical ID. Require path syntax for these
        # two ambiguous labels, but still check actual file references there.
        figure_ref = field in {"figure", "chart"} and (
            "/" in obj or chr(92) in obj or bool(re.search(r"\.(?:png|svg|pdf|jpe?g|tiff?)$", obj, re.I))
        )
        if (collection or figure_ref or field in ARTIFACT_FIELDS or
                field.endswith(("_path", "_file", "_filename"))):
            if field not in {"input_path", "source_path", "original_path"}:
                yield obj


def missing_artifacts(out, result):
    failures = []
    for ref in sorted(set(output_references(result))):
        try:
            candidate = within(out, ref.replace("\\", "/"))
            if not candidate.is_file():
                failures.append(f"missing output artifact: {ref}")
        except (ValueError, OSError):
            failures.append(f"invalid output artifact path: {ref}")
    return failures


def build(case_path, plan_path, out_dir):
    cp = Path(case_path).resolve()
    case = read_case(cp)
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print(json.dumps({"status": "failed", "detail": "use a new empty output directory; prior artifacts left unchanged"}))
        return 2
    ctx = {"sources": {}, "figures": {}, "issues": [], "changes": []}
    stage = None
    plan = {}
    try:
        candidate = read(plan_path)
        if not isinstance(candidate, dict):
            raise ValueError("plot plan JSON root must be an object")
        plan = candidate
        status_values = plan.get("status_values", {})
        if not isinstance(status_values, dict):
            raise ValueError("status_values must be an object")
        ctx["status_values"] = status_values
        snapshot(cp, out/"case_original.json")
        write(out/"case_snapshot.json", case)
        write(out/"plan.json", plan)
        code_dir = out/"reproduce"
        code_dir.mkdir(exist_ok=True)
        for code in ("run.py", "data_core.py", "figures.py"):
            shutil.copyfile(Path(__file__).parent/code, code_dir/code)
        (out/"source_snapshots").mkdir(exist_ok=True)
        inputs = plan.get("sources") or {"primary": plan.get("source")}
        if not isinstance(inputs, dict) or not inputs or len(inputs) > 16:
            raise ValueError("use one source or 1–16 named sources")
        material = {}
        replay_sources = {}
        artifacts = out/"figures"
        artifacts.mkdir(exist_ok=True)
        for key, source in inputs.items():
            key = slug(key)
            if not isinstance(source, dict) or not isinstance(source.get("path"), str):
                raise ValueError(f"{key}: source.path must name an actual input file")
            raw = within(cp.parent, source["path"])
            if not raw.is_file():
                raise FileNotFoundError(f"{key}: actual source {source['path']} not found")
            if raw.stat().st_size > 256 * 2**20:
                raise ValueError(f"{key}: source exceeds the 256 MiB snapshot limit")
            if Path(str(raw)+"-wal").exists() or Path(str(raw)+"-journal").exists():
                raise ValueError(f"{key}: live SQLite sidecar present; obtain a stable backup first")
            dst = out/"source_snapshots"/(key + raw.suffix)
            digest = snapshot(raw, dst)
            columns, rows, meta = load_source(dst, source)
            material[key] = (rows, columns)
            replay_sources[key] = dict(source, path=dst.relative_to(out).as_posix())
            rowfile = f"source_snapshots/{key}.rows.json"
            write(out/rowfile, rows)
            ctx["sources"][key] = {"input": source["path"],
              "snapshot": dst.relative_to(out).as_posix(), "sha256": digest,
              "rows": rowfile, "row_count": len(rows), "columns": columns,
              "query": source.get("query"), "read_audit": meta}
        default_source = plan.get("default_source", next(iter(material)))
        if not isinstance(default_source, str) or default_source not in material:
            raise ValueError("default_source must name a supplied source")
        replay = dict(plan, sources=replay_sources, default_source=default_source)
        replay.pop("source", None)
        write(out/"replay_plan.json", replay)
        from figures import render
        plots = plan.get("plots")
        if not isinstance(plots, list) or not 1 <= len(plots) <= 24:
            raise ValueError("supply 1–24 explicit plot specifications")
        seen = set()
        for idx, p in enumerate(plots, 1):
            key = f"plot #{idx}"
            try:
                if not isinstance(p, dict):
                    raise ValueError("plot specification must be an object")
                key = slug(p.get("id"))
                if key in seen:
                    raise ValueError(f"duplicate plot id: {key}")
                seen.add(key)
                source_id = p.get("source", default_source)
                if not isinstance(source_id, str) or source_id not in material:
                    raise ValueError(f"unknown plot source: {source_id!r}")
                rows, columns = material[source_id]
                figdir = artifacts/key
                figdir.mkdir(exist_ok=True)
                summary = render(p, rows, columns, figdir)
                for f in summary["files"]:
                    actual = within(figdir, f["name"])
                    if not actual.is_file() or sha(actual) != f["sha256"]:
                        raise ValueError(f"figure artifact did not match render manifest: {f['name']}")
                    f["path"] = actual.relative_to(out).as_posix()
                summary["caption_file"] = (figdir/"caption.txt").relative_to(out).as_posix()
                ctx["figures"][key] = {"manifest": summary,
                                      "directory": figdir.relative_to(out).as_posix()}
                for detail in summary.get("warnings", []):
                    if "glyph" in detail.lower() or "layout" in detail.lower():
                        ctx["issues"].append({"figure": key, "kind": "render_quality",
                                              "detail": detail})
            except (ValueError, RuntimeError, OSError, TypeError, KeyError, IndexError) as e:
                ctx["issues"].append({"figure": key, "kind": "figure_failed", "detail": str(e)})
        if not ctx["figures"]:
            stage = "failed"
        ctx["changes"] = [{"source": k, "operation": "byte-preserving source snapshot and read"}
                          for k in ctx["sources"]]
        write(out/"analysis.json", ctx)
    except FileNotFoundError as e:
        stage = "missing_input"
        ctx["issues"].append({"kind": stage, "detail": str(e)})
    except Exception as e:
        stage = "failed"
        ctx["issues"].append({"kind": stage, "detail": f"{type(e).__name__}: {e}"})

    write(out/"analysis.json", ctx)
    bindings = plan.get("result_fields")
    if bindings is not None and not isinstance(bindings, dict):
        ctx["issues"].append({"kind": "invalid_plan", "detail": "result_fields must be an object"})
        bindings, stage = None, "failed"
    data, checks = result_payload(case, ctx, bindings, stage)
    missing = missing_artifacts(out, data)
    if missing:
        ctx["issues"].extend({"kind": "artifact_reference", "detail": m} for m in missing)
        data, checks = result_payload(case, ctx, bindings, stage or "partial")
        write(out/"analysis.json", ctx)
    checks["artifact_errors"] = missing
    write(out/"result.json", data)
    write(out/"contract_check.json", checks)
    files = [{"path": f.relative_to(out).as_posix(), "bytes": f.stat().st_size,
              "sha256": sha(f)} for f in sorted(out.rglob("*"))
             if f.is_file() and not f.is_symlink() and f != out/"manifest.json"]
    write(out/"manifest.json", {"python": platform.python_version(),
                              "case_id": id_of(case), "files": files})
    print(json.dumps(checks, ensure_ascii=False))
    return 0 if checks["status"] == "ok" and not checks["schema_errors"] else 2


def verify(out_dir):
    p = Path(out_dir).resolve()
    errors = []
    paths = set()
    verified = 0
    artifact_errors = []
    try:
        entries = read(p/"manifest.json")["files"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("manifest.files must be a nonempty list")
        for e in entries:
            ref = e["path"]
            f = within(p, ref)
            if ref != f.relative_to(p).as_posix() or ref in paths or ref == "manifest.json":
                raise ValueError(f"duplicate or noncanonical manifest path: {ref!r}")
            paths.add(ref)
            if not f.is_file() or f.stat().st_size != e["bytes"] or sha(f) != e["sha256"]:
                errors.append(ref)
            else:
                verified += 1
        actual = {
            f.relative_to(p).as_posix() for f in p.rglob("*")
            if f.is_file() and not f.is_symlink() and f != p/"manifest.json"
            and "__pycache__" not in f.relative_to(p).parts
        }
        errors.extend(f"unlisted file: {ref}" for ref in sorted(actual - paths))
        for ref in ("result.json", "contract_check.json", "analysis.json"):
            if ref not in paths:
                errors.append(f"required file not in manifest: {ref}")
        if "result.json" in paths and "result.json" not in errors:
            artifact_errors = missing_artifacts(p, read(p/"result.json"))
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as e:
        errors.append(f"invalid output manifest or result: {e}")
    print(json.dumps({"verified": verified, "bad_paths": errors,
                      "artifact_errors": artifact_errors}))
    return int(bool(errors or artifact_errors))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("inspect")
    a.add_argument("--case", required=True)
    a = sub.add_parser("source")
    a.add_argument("path")
    a.add_argument("--table")
    a = sub.add_parser("build")
    a.add_argument("--case", required=True)
    a.add_argument("--plan", required=True)
    a.add_argument("--out", required=True)
    a = sub.add_parser("verify")
    a.add_argument("--out", required=True)
    x = ap.parse_args()
    if x.cmd == "build":
        return build(x.case, x.plan, x.out)
    if x.cmd == "verify":
        return verify(x.out)
    val = describe(x.case) if x.cmd == "inspect" else inspect_source(Path(x.path), x.table)
    print(json.dumps(val, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())