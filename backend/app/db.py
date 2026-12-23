import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config


@contextmanager
def connect():
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS analyses(
            id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT NOT NULL, updated TEXT NOT NULL,
            name TEXT NOT NULL, lat REAL, lon REAL, scene_id TEXT NOT NULL,
            roof_area REAL, capacity REAL, annual_kwh REAL, payback REAL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS irradiation(key TEXT PRIMARY KEY, data TEXT NOT NULL);""")


def cache_get(key):
    with connect() as c:
        r = c.execute("SELECT data FROM irradiation WHERE key=?", (key,)).fetchone()
    return json.loads(r["data"]) if r else None


def cache_put(key, data):
    with connect() as c:
        c.execute("INSERT OR REPLACE INTO irradiation VALUES(?,?)", (key, json.dumps(data)))


def save(d, analysis_id=None):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    vals = (now, d["name"], d["lat"], d["lon"], d["scene_id"], d["roof"]["area_m2"],
            d["results"]["capacity_kwp"], d["results"]["annual_kwh"], d["results"]["payback_years"], json.dumps(d))
    with connect() as c:
        if analysis_id:
            c.execute("UPDATE analyses SET updated=?,name=?,lat=?,lon=?,scene_id=?,roof_area=?,capacity=?,"
                      "annual_kwh=?,payback=?,data=? WHERE id=?", vals + (analysis_id,))
            return analysis_id
        return c.execute("INSERT INTO analyses(created,updated,name,lat,lon,scene_id,roof_area,capacity,"
                         "annual_kwh,payback,data) VALUES(?,?,?,?,?,?,?,?,?,?,?)", (now,) + vals).lastrowid


def get(analysis_id):
    with connect() as c:
        r = c.execute("SELECT * FROM analyses WHERE id=?", (analysis_id,)).fetchone()
    return {**json.loads(r["data"]), "id": r["id"], "created": r["created"], "updated": r["updated"]} if r else None


def listing(q=""):
    esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    with connect() as c:
        rows = c.execute("SELECT id,created,updated,name,lat,lon,roof_area,capacity,annual_kwh,payback FROM analyses "
                         "WHERE name LIKE ? ESCAPE '\\' ORDER BY updated DESC, id DESC", (f"%{esc}%",)).fetchall()
    return [dict(r) for r in rows]


def delete(analysis_id):
    with connect() as c:
        return c.execute("DELETE FROM analyses WHERE id=?", (analysis_id,)).rowcount > 0
