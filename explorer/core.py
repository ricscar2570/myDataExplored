"""A single-writer DuckDB catalog with immutable, quality-gated full snapshots."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import time

import duckdb

COLUMNS = ["event_id", "timestamp", "category", "value"]
DIMS = {"category": "category", "day": "strftime(ts, '%Y-%m-%d')"}
METRICS = {"total": "sum(amount)", "records": "count(*)", "mean": "round(avg(amount),2)"}
CONTRACT = "activity-v1"


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        raise ValueError("use UTC seconds")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")


def identity(name, owner):
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_]{1,39}", name):
        raise ValueError("invalid product")
    if not isinstance(owner, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9 _-]{1,39}", owner):
        raise ValueError("invalid owner")


def connect(path):
    db = duckdb.connect(str(path), config={"threads": 2, "memory_limit": "1GB",
                                         "autoinstall_known_extensions": False,
                                         "autoload_known_extensions": False})
    db.execute("""
        create sequence if not exists attempt;
        create table if not exists catalog(
          name varchar primary key, owner varchar, active bigint, checked timestamp);
        create table if not exists runs(
          id bigint primary key, name varchar, owner varchar, parent bigint,
          fingerprint varchar, checked timestamp, state varchar, profile json,
          duration_ms double, recorded timestamp default current_timestamp);
        create table if not exists views_saved(
          product varchar, title varchar, dimension varchar, metric varchar, category varchar,
          primary key(product,title))
    """)
    return db


def table(version):
    if type(version) is not int or version < 1:
        raise ValueError("invalid version")
    return f"snapshot_{version}"


def stage(db, path):
    reader = {".csv": "read_csv(?, header=true, all_varchar=true, delim=',', strict_mode=true)",
              ".parquet": "read_parquet(?, hive_partitioning=false)"}.get(path.suffix)
    if not reader:
        return "format"
    try:
        db.execute(f"create or replace temp table incoming as select * from {reader}", [str(path)])
    except duckdb.Error:
        return "parse"
    if [r[0] for r in db.execute("describe incoming").fetchall()] != COLUMNS:
        return "schema"
    db.execute("""
        create or replace temp table candidate as
        select case when regexp_full_match(event_id::varchar,'[1-9][0-9]{0,17}')
                    then try_cast(event_id as bigint) end as id,
          case when left("timestamp"::varchar, 4) <> '0000' and regexp_full_match("timestamp"::varchar,'[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z')
                    then try_strptime("timestamp"::varchar,'%Y-%m-%dT%H:%M:%SZ') end as ts,
          case when regexp_full_match(category::varchar,'[A-Za-z][A-Za-z0-9 _-]{0,47}')
                    then category::varchar end as category,
          case when regexp_full_match("value"::varchar,'[0-9]{1,9}')
                    then try_cast("value" as bigint) end as amount
        from incoming
    """)
    db.execute("drop table incoming")
    return None


def profile(db, checked, expected, baseline):
    row = db.execute("""
        select count(*), count(*) filter(where id is null or ts is null or category is null or amount is null),
               count(id)-count(distinct id), max(ts), count(distinct category), coalesce(sum(amount),0)
        from candidate
    """).fetchone()
    n, invalid, duplicates, last, categories, total = row
    lag = int((checked-last).total_seconds()) if last else None
    tests = {"volume": n == expected and n > 0, "validity": not invalid,
             "uniqueness": not duplicates, "freshness": lag is not None and 0 <= lag <= 86400,
             "cardinality": 1 <= categories <= 100000,
             "volume_drop": baseline is None or n*10 >= baseline*7}
    return dict(rows=n, invalid=invalid, duplicates=duplicates, categories=categories,
                total=total, lag_s=lag, expected=expected, baseline=baseline,
                failures=[k for k, ok in tests.items() if not ok])


def drift(db, parent):
    # Total variation distance of category frequencies. Empty or invalid
    # candidates fail their own contract and do not enter this comparison.
    return db.execute(f"""
        with a as (select category, count(*)/sum(count(*)) over () as p
                   from {table(parent)} group by category),
             b as (select category, count(*)/sum(count(*)) over () as q
                   from candidate group by category)
        select sum(abs(coalesce(p, 0)-coalesce(q, 0)))/2
        from a full join b using(category)""").fetchone()[0]


def load(db, name, owner, source, expected, as_of):
    identity(name, owner)
    checked = instant(as_of)
    if type(expected) is not int or not 1 <= expected <= 10000000:
        raise ValueError("expected must be 1..10000000")
    start = time.perf_counter()
    prev = db.execute("""select c.active,c.checked,c.owner,r.fingerprint,r.profile
        from catalog c join runs r on r.id=c.active where c.name=?""", [name]).fetchone()
    if prev and prev[2] != owner:
        raise ValueError("owner mismatch")
    parent = prev[0] if prev else None
    with tempfile.TemporaryDirectory() as work:
        # Copy once. Hash and load the same private snapshot, with no user paths in SQL.
        extension = source.suffix.lower()
        if extension not in {".csv", ".parquet"}:
            raise ValueError("unsupported format")
        path = Path(work)/("input"+extension)
        shutil.copyfile(source, path)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        issue = "out_of_order" if prev and checked < prev[1] else stage(db, path)
    try:
        result = (dict(failures=[issue], expected=expected) if issue else
                  profile(db, checked, expected, json.loads(prev[4])["rows"] if prev else None))
        replay = prev and digest == prev[3]
        if parent and not result["failures"]:
            result["distribution_shift"] = 0.0 if replay else round(drift(db, parent), 8)
            if result["distribution_shift"] > 0.4:
                result["failures"].append("distribution_shift")
        state = "blocked" if result["failures"] else ("replay" if replay else "published")
        db.execute("begin")
        try:
            run = db.execute("select nextval('attempt')").fetchone()[0]
            if state == "published":
                db.execute(f"create table {table(run)} as select * from candidate")
                actual = db.execute(f"select count(*), sum(amount) from {table(run)}").fetchone()
                if actual != (result["rows"], result["total"]):
                    raise ValueError("write mismatch")
                db.execute("insert or replace into catalog values (?, ?, ?, ?)", [name, owner, run, checked])
            elif state == "replay":
                db.execute("update catalog set checked=? where name=?", [checked, name])
            elapsed = round((time.perf_counter()-start)*1000, 3)
            db.execute("insert into runs values (?,?,?,?,?,?,?,?,?,default)",
                       [run, name, owner, parent, digest, checked, state, json.dumps(result), elapsed])
            db.execute("commit")
        except Exception:
            db.execute("rollback")
            raise
        return dict(run=run, active=run if state == "published" else parent, state=state,
                    profile=result, duration_ms=elapsed)
    finally:
        db.execute("drop table if exists temp.incoming")
        db.execute("drop table if exists temp.candidate")


def products(db):
    result = []
    for name, owner, active, last, details, status in db.execute("""
      select c.name,c.owner,c.active,c.checked,(select profile from runs where name=c.name and state != 'blocked' order by id desc limit 1),
        (select state from runs where name=c.name order by id desc limit 1)
      from catalog c join runs r on r.id=c.active order by c.name""").fetchall():
        result.append(dict(name=name, owner=owner, active=active, checked=last.isoformat()+"Z",
                           profile=json.loads(details), status=status, contract=CONTRACT))
    return result


def history(db, name):
    return [dict(id=i, parent=p, state=s, source=h, checked=t.isoformat()+"Z",
                 profile=json.loads(q), duration_ms=d)
            for i, p, s, h, t, q, d in db.execute("""
               select id,parent,state,fingerprint,checked,profile,duration_ms
               from runs where name=? order by id desc limit 50""", [name]).fetchall()]


def query(db, name, dimension, metric, category="", limit=100):
    if dimension not in DIMS or metric not in METRICS:
        raise ValueError("unsupported grouping or measure")
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("limit out of range")
    if not isinstance(category, str) or len(category) > 48:
        raise ValueError("invalid filter")
    row = db.execute("select active from catalog where name=?", [name]).fetchone()
    if not row:
        raise ValueError("unknown product")
    where = "where category=?" if category else ""
    order = "1" if dimension == "day" else "2 desc, 1"
    rows = db.execute(f"""select {DIMS[dimension]} as label, {METRICS[metric]} as measure
                       from {table(row[0])} {where} group by 1 order by {order} limit ?""",
                      ([category] if category else [])+[limit+1]).fetchall()
    return dict(active=row[0], truncated=len(rows)>limit, rows=rows[:limit])


def save(db, name, title, dimension, metric, category):
    identity(name, title)
    query(db, name, dimension, metric, category, 1)
    db.execute("insert or replace into views_saved values (?,?,?,?,?)",
               [name, title, dimension, metric, category])


def views(db, name):
    return [dict(title=t, dimension=d, metric=m, category=c)
            for t, d, m, c in db.execute("""select title,dimension,metric,category
                from views_saved where product=? order by title""", [name]).fetchall()]


def metrics(db):
    lines = [f'mde_runs_total{{state="{state}"}} {n}' for state, n in db.execute(
        "select state,count(*) from runs group by 1 order by 1").fetchall()]
    for p in products(db):
        for key in ["rows", "lag_s", "categories"]:
            lines.append(f'mde_{key}{{product="{p["name"]}"}} {p["profile"][key]}')
        lines.append(f'mde_blocked{{product="{p["name"]}"}} {int(p["status"]=="blocked")}')
    return "\n".join(lines)+"\n"
