"""Bounded table reads; no implicit cleaning and no database writes."""
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

ROW_LIMIT=100_000
DB_EXT={".db",".sqlite",".sqlite3",".db3"}

def number(value):
    try:
        n=float(value)
    except (TypeError,ValueError,OverflowError):
        return None
    return n if math.isfinite(n) else None

def atomic(value):
    if isinstance(value,bytes):
        return {"type":"bytes","length":len(value),"sha256":hashlib.sha256(value).hexdigest()}
    if isinstance(value,float) and not math.isfinite(value):
        return str(value)
    return value

def _headers(columns):
    if not columns or any(not c.strip() for c in columns) or len(set(columns))!=len(columns):
        raise ValueError("column names must be nonempty and unique")
    return list(columns)

def _quote(name):
    if not isinstance(name,str) or not name or "\0" in name:
        raise ValueError("invalid table identifier")
    return '"' + name.replace('"','""') + '"'

def _tables(db):
    return [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")]

def _open(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db

def _sql(db, source):
    tables=_tables(db)
    q=source.get("query")
    if not q:
        t=source.get("table") or (tables[0] if len(tables)==1 else None)
        if t not in tables:
            raise ValueError(f"select an actual table from {tables}")
        q="SELECT * FROM "+_quote(t)
    if not isinstance(q,str) or not re.match(r"^\s*(SELECT|WITH)\b",q,re.I):
        raise ValueError("only a single read query is allowed")
    allowed={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION}
    if hasattr(sqlite3,"SQLITE_RECURSIVE"):
        allowed.add(sqlite3.SQLITE_RECURSIVE)
    def authorizer(op,a,b,*_):
        if op==sqlite3.SQLITE_FUNCTION and (b or a or "").lower() in {"load_extension","readfile","writefile","fts3_tokenizer"}:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK if op in allowed else sqlite3.SQLITE_DENY
    db.set_authorizer(authorizer)
    left=100_000
    def progress():
        nonlocal left
        left-=1
        return int(left<=0)
    db.set_progress_handler(progress,1000)
    cur=db.execute(q)
    columns=_headers([a[0] for a in cur.description])
    raw=cur.fetchmany(ROW_LIMIT+1)
    if len(raw)>ROW_LIMIT:
        raise ValueError(f"read exceeds {ROW_LIMIT} rows; use a transparent query")
    return columns,[dict(zip(columns,map(atomic,r))) for r in raw],q

def _csv(path,source):
    with Path(path).open("r",newline="",encoding=source.get("encoding","utf-8-sig")) as f:
        delimiter=source.get("delimiter")
        if delimiter is None:
            if Path(path).suffix.lower()==".tsv":
                delimiter="\t"
            else:
                sample=f.read(16384); f.seek(0)
                try:
                    delimiter=csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
                except csv.Error:
                    delimiter=","
        if not isinstance(delimiter,str) or len(delimiter)!=1:
            raise ValueError("delimiter must be a literal one-character separator")
        r=csv.reader(f,delimiter=delimiter,strict=True)
        columns=_headers(next(r,[]))
        rows=[]
        for row in r:
            if not row:
                continue
            if len(row)!=len(columns):
                raise ValueError(f"wrong field count on physical line {r.line_num}")
            rows.append(dict(zip(columns,row)))
            if len(rows)>ROW_LIMIT:
                raise ValueError(f"read exceeds {ROW_LIMIT} rows")
    return columns,rows,delimiter

def load_source(path,source):
    path=Path(path)
    if path.suffix.lower() in DB_EXT:
        db=_open(path)
        try:
            cols,rows,method=_sql(db,source)
        except sqlite3.Error as e:
            raise ValueError(f"read-only SQL failed: {e}") from e
        finally:
            db.close()
        kind="sqlite"
    elif path.suffix.lower() in (".csv",".tsv",".txt",".tab"):
        cols,rows,method=_csv(path,source)
        kind="delimited"
    else:
        raise ValueError(f"unsupported source suffix {path.suffix}")
    dup=len(rows)-len({json.dumps(r,sort_keys=True,ensure_ascii=False) for r in rows})
    stats={}
    for c in cols:
        vals=[r[c] for r in rows if r[c] is not None and str(r[c]).strip()]
        stats[c]={"blank":len(rows)-len(vals),"numeric":sum(number(v) is not None for v in vals)}
    return cols,rows,{"kind":kind,"query_or_separator":method,"duplicates_retained":dup,
                      "row_id":"one-based index in the exported read snapshot","profile":stats}

def inspect_source(path,table=None):
    path=Path(path)
    if path.suffix.lower() in DB_EXT and table is None:
        db=_open(path)
        try:
            tables=_tables(db)
            return {"table_columns":{t:[x[1] for x in db.execute("PRAGMA table_info("+_quote(t)+")")]
                                     for t in tables}}
        finally:
            db.close()
    cols,rows,meta=load_source(path,{"table":table})
    return {"columns":cols,"row_count":len(rows),"first_rows":rows[:8],"read_audit":meta}