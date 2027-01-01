"""Persist only explicitly permitted observations locally; no receipts or credentials."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


def record(path: Path, stores, offers):
    """Store manual/authorized observations only when explicitly opted in.
    Exclude synthetic and Open Prices records; do not combine ODbL data with private catalogs.
    """
    locations = {s.name: s.location for s in stores}
    rows = [(o.store, locations[o.store], o.item_key, o.product, str(o.package_quantity),
             o.unit, o.price, int(o.available), o.observed_at, o.source)
            for o in offers if not o.observed_only and not o.session_only and "synthetic demo" not in o.source.casefold()]
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS price_observations (
          store TEXT, location TEXT, item_key TEXT, product TEXT, package_quantity TEXT,
          unit TEXT, price_cents INTEGER, available INTEGER, observed_at TEXT, source TEXT,
          PRIMARY KEY(store,location,item_key,product,package_quantity,unit,observed_at,source))""")
        db.executemany("INSERT INTO price_observations VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO UPDATE SET price_cents=excluded.price_cents,available=excluded.available", rows)
    return len(rows)


def history_rows(path: Path):
    if not path.is_file():
        raise ValueError("No price history database exists")
    with closing(sqlite3.connect(path)) as db, db:
        return db.execute("SELECT * FROM price_observations ORDER BY store,location,item_key,observed_at,product").fetchall()
