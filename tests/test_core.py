from datetime import datetime
import json
from pathlib import Path
import random

import pytest
from hypothesis import given, strategies as st

from explorer import core as c
from explorer.service import UI, seed
from explorer.atlas import export
from explorer.benchmark import measure

AT = "2026-06-29T12:00:00Z"
SAMPLE = UI/"sample.csv"
NAME = "orders"
OWNER = "Ops"


@pytest.fixture
def db():
    with c.connect(":memory:") as con:
        yield con


def publish(db, src=SAMPLE, n=4, at=AT):
    return c.load(db, NAME, OWNER, src, n, at)


def source(root, rows):
    path = root/"data.csv"
    path.write_text(",".join(c.COLUMNS)+"\n"+"\n".join(rows)+"\n")
    return path


def test_replay_and_visibility(db):
    first = publish(db)
    again = publish(db)
    assert first["state"] == "published" and again["state"] == "replay"
    assert first["active"] == again["active"]
    assert c.products(db)[0]["profile"]["total"] == 1330
    assert c.history(db, NAME)[0]["parent"] == first["run"]
    assert db.sql("select count(*) from information_schema.tables where table_name like 'snapshot_%'").fetchone()[0] == 1
    assert 'mde_runs_total{state="replay"} 1' in c.metrics(db)
    assert 'mde_rows{product="orders"} 4' in c.metrics(db)


@pytest.mark.parametrize("field,bad", [(i,v) for i, values in enumerate([
    ["", "0", "00", "-1", "3.5", "1e2", "1"*19, " 3", "+1", "NaN"],
    ["", "1", "2026-06-29", "2026-02-29T12:00:00Z", "2026-06-29T25:00:00Z",
     "0000-06-29T12:00:00Z", "2026-06-28T24:00:00Z", "2026-06-28T23:59:60Z",
     "2026-06-29 12:00:00", "2026-06-29T11:00:00+01:00"],
    ["", "1", "=SUM", "A"*49, " A", "?", "@x", "-A", "A;B"],
    ["", "-1", "0.5", "NaN", "inf", "2e9", "1"*10, " 3", "+8"]]) for v in values])
def test_bad_row(db, tmp_path, field, bad):
    fields = ["1", AT, "Finance", "2"]
    fields[field] = bad
    r = publish(db, source(tmp_path, [",".join(fields)]), 1)
    assert r["state"] == "blocked" and r["active"] is None
    assert "validity" in r["profile"]["failures"]
    assert not c.products(db)


@pytest.mark.parametrize("bad", [None, "", 3, "a", "_abc", "ABC", "../x", "a.b", "a "*10, "a"*41])
def test_bad_product(bad):
    with pytest.raises(ValueError):
        c.identity(bad, OWNER)


@pytest.mark.parametrize("bad", [None, "", 2, "a", "1ab", "a"*41, "x/y", "x:y"])
def test_bad_owner(bad):
    with pytest.raises(ValueError):
        c.identity(NAME, bad)


@pytest.mark.parametrize("bad", [None, "2024-01-01", "2024-02-30T00:00:00Z", 2, AT.lower(), AT+" "])
def test_bad_time(bad):
    with pytest.raises(ValueError):
        c.instant(bad)


@pytest.mark.parametrize("bad", [None, True, 0, -1, 10000001, 1.5, "4"])
def test_bad_size(db, bad):
    with pytest.raises(ValueError):
        publish(db, n=bad)


def test_lag_boundaries(db):
    assert publish(db, at="2026-06-29T10:59:59Z")["state"] == "blocked"
    assert publish(db, at="2026-06-29T11:00:00Z")["state"] == "published"
    assert publish(db, at="2026-06-30T11:00:00Z")["state"] == "replay"
    assert c.products(db)[0]["profile"]["lag_s"] == 86400
    assert publish(db, at="2026-06-30T11:00:01Z")["profile"]["failures"] == ["freshness"]
    assert publish(db)["profile"]["failures"] == ["out_of_order"]
    assert 'mde_blocked{product="orders"} 1' in c.metrics(db)


def test_owner_format_and_schema(db, tmp_path):
    publish(db)
    with pytest.raises(ValueError, match="owner"):
        c.load(db, NAME, "Other", SAMPLE, 4, AT)
    with pytest.raises(ValueError):
        publish(db, tmp_path/"data.xls")
    path = tmp_path/"bad.csv"
    path.write_text(SAMPLE.read_text().replace("category", "segment"))
    assert publish(db, path)["profile"]["failures"] == ["schema"]
    path = tmp_path/"bad.parquet"
    path.write_bytes(b"invalid")
    assert publish(db, path)["profile"]["failures"] == ["parse"]
    assert c.query(db, NAME, "day", "records")["rows"] == [("2026-06-28", 2), ("2026-06-29", 2)]


def test_release_recovery_and_saved_lineage(db, tmp_path):
    v1 = publish(db)["active"]
    c.save(db, NAME, "Daily", "day", "total", "Direct")
    assert c.views(db, NAME)[0]["title"] == "Daily"
    assert publish(db, n=5)["profile"]["failures"] == ["volume"]
    path = tmp_path/"new.csv"
    path.write_text(SAMPLE.read_text().replace("4,2026", "3,2026"))
    assert publish(db, path)["profile"]["failures"] == ["uniqueness"]
    assert c.products(db)[0]["active"] == v1
    path.write_text(SAMPLE.read_text().replace("500", "600"))
    v2 = publish(db, path)["active"]
    assert v1 != v2 and c.history(db, NAME)[0]["parent"] == v1
    assert c.products(db)[0]["status"] == "published"
    assert c.query(db, NAME, "category", "mean", "Direct")["rows"] == [("Direct", 540)]
    assert db.sql(f"select sum(amount) from {c.table(v1)}").fetchone() == (1330,)
    assert c.views(db, NAME)[0]["category"] == "Direct"


def test_distribution_and_volume(db, tmp_path):
    def send(n, k):
        return publish(db, source(tmp_path, [f"{i+1},{AT},{'Alpha' if i < k else 'Beta'},0"
                                            for i in range(n)]), n)
    assert send(10, 10)["state"] == "published"
    assert send(10, 5)["profile"]["failures"] == ["distribution_shift"]
    assert send(6, 6)["profile"]["failures"] == ["volume_drop"]
    assert send(10, 6)["profile"]["distribution_shift"] == 0.4
    assert send(7, 4)["state"] == "published"


@pytest.mark.parametrize("dimension,metric,category,limit", [
    ("bad", "total", "", 1), ("category", "bad", "", 10), ("day", "total", "", True),
    ("day", "total", "", 1001), ("day", "total", "", 0), ("day", "mean", None, 2),
    ("day", "total", "x"*49, 1)])
def test_bad_query(db, dimension, metric, category, limit):
    with pytest.raises(ValueError):
        c.query(db, NAME, dimension, metric, category, limit)


def test_truncation(db):
    with pytest.raises(ValueError):
        c.query(db, NAME, "day", "mean")
    with pytest.raises(ValueError):
        c.table(-1)
    publish(db)
    block = c.query(db, NAME, "category", "total", limit=1)
    assert block["truncated"] and block["rows"] == [("Direct", 980)]
    assert c.query(db, NAME, "category", "total", "D'irect")["rows"] == []


@pytest.mark.parametrize("failure", ["create table snapshot_", "insert or replace into catalog", "insert into runs"])
def test_transaction_rollback(db, tmp_path, failure):
    first = publish(db)
    class Fail:
        def execute(self, sql, *args):
            if sql.startswith(failure):
                raise RuntimeError("interrupted")
            return db.execute(sql, *args)
    path = tmp_path/"input.csv"
    path.write_text(SAMPLE.read_text().replace("480", "999"))
    with pytest.raises(RuntimeError):
        publish(Fail(), path)
    assert c.products(db)[0]["active"] == first["active"]
    assert len(c.history(db, NAME)) == 1
    assert not db.sql("select * from information_schema.tables where table_name='snapshot_2'").fetchall()
    assert publish(db, path)["state"] == "published"


@given(st.dates(min_value=datetime(2000,1,1).date(), max_value=datetime(2099,12,31).date()))
def test_utc(day):
    assert c.instant(day.isoformat()+"T23:59:59Z").date() == day


@pytest.mark.parametrize("seed_id", range(10))
def test_independent_aggregate(db, tmp_path, seed_id):
    rng = random.Random(seed_id)
    rows, totals = [], {}
    for i in range(500):
        cat, value = rng.choice(["Finance", "Health", "Education"]), rng.randrange(100000)
        rows.append(f"{i+1},{AT},{cat},{value}")
        totals[cat] = totals.get(cat, 0)+value
    rng.shuffle(rows)
    assert publish(db, source(tmp_path, rows), len(rows))["state"] == "published"
    assert dict(c.query(db, NAME, "category", "total")["rows"]) == totals


def test_durable(tmp_path):
    path = tmp_path/"catalog.duckdb"
    with c.connect(path) as db:
        seed(db)
        seed(db)
    with c.connect(path) as db:
        assert len(c.products(db)) == 3 and c.history(db, "support")[0]["state"] == "blocked"
    demo = tmp_path/"demo.html"
    export(demo)
    assert "window.MDE=" in demo.read_text() and '<script src=' not in demo.read_text()


def test_scale(tmp_path):
    with pytest.raises(ValueError):
        measure(tmp_path, 10)
    result = measure(tmp_path, 100000)
    assert result["groups"] == 100000 and not result["mismatches"]
