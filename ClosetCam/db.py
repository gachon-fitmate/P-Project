"""The team's Fitmate DB (Supabase, table clothes) <-> the door camera, over Supabase's REST API.
Set in the environment, or in the repo's .env (dotenv(), never committed):  SUPABASE_URL, SUPABASE_KEY (a server key: the camera
writes), FITMATE_USER_ID (or IMPORT_USER_ID). FITMATE_NO_DB=1 keeps it off (trying things without touching the team DB)
Unset -> off: everything stays on this PC exactly as before.
  pull(): the user's clothes rows + their photo -> db_cache/<id>/front.<ext>, used as registered garments (live.garments).
          The DB keeps one photo per garment: back.* / side.* put in the same folder by hand stay local and are used too.
  push(e): after a move of a DB garment, the columns the table has get it; what it has no column for -> db_local.jsonl.
  place(item, slot): the inside camera saw it hung on rail slot 1-8 (live.py pairs the cameras) -> storage_location.
  storage_location says both (user, 12-10): a slot number 1-8 = in the closet, on that slot; null or any other number = out (push() of a 출고 empties
          it). is_available is neither read nor written. A 입고 the inside camera did not pair has no slot: it stays null.
  inside(): storage_location as pulled: a DB garment starts in or out of the closet as the DB says (track.Track inside=).
Unregistered / unsure garments have no row: they stay in the local log (track.jsonl) only."""
import json, os, re, shutil
from datetime import datetime
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent
CACHE, LOCAL = ROOT / "db_cache", ROOT / "db_local.jsonl"
TABLE = "clothes"
TIMEOUT = 15


def dotenv():
    """the three settings from the repo's .env (P-Project/.env, gitignored) into the environment when it has not got them:
    live.py and camweb.py call this when started, so a PC with that file reaches the DB with no setup. Only these three are
    read (the file holds other services' keys too); FITMATE_USER_ID may be there as IMPORT_USER_ID. FITMATE_NO_DB=1: off.
    Tests import db without calling this, so they never reach the real DB"""
    if os.environ.get("FITMATE_NO_DB"):
        for k in ("SUPABASE_URL", "SUPABASE_KEY", "FITMATE_USER_ID"):
            os.environ.pop(k, None)
        return
    f = {}
    for p in (ROOT.parent / ".env", ROOT / ".env"):
        if p.exists():
            for l in p.read_text(encoding="utf-8-sig").splitlines():
                k, eq, v = l.partition("=")
                if eq and k.strip() in ("SUPABASE_URL", "SUPABASE_KEY", "FITMATE_USER_ID", "IMPORT_USER_ID"):
                    f.setdefault(k.strip(), v.strip().strip("\"'"))
    f.setdefault("FITMATE_USER_ID", f.pop("IMPORT_USER_ID", ""))
    for k, v in f.items():
        if v and not os.environ.get(k):
            os.environ[k] = v


def env():
    return os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_KEY", ""), os.environ.get("FITMATE_USER_ID", "")


def on():
    return all(env())


def _get(path, **kw):
    url, key, _ = env()
    r = requests.request(kw.pop("method", "GET"), f"{url}{path}", timeout=TIMEOUT,
                         headers={"apikey": key, "Authorization": f"Bearer {key}", **kw.pop("headers", {})}, **kw)
    r.raise_for_status()
    return r


def ids():
    """{garment key shown: row id} of what the last pull kept"""
    f = CACHE / "ids.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def columns():
    f = CACHE / "columns.json"
    return set(json.loads(f.read_text(encoding="utf-8"))) if f.exists() else set()


def inside():
    """{garment key: in the closet} as the DB's storage_location said at the last pull (or last write): where Track starts"""
    out = {}
    for k, i in ids().items():
        if (f := CACHE / i / "row.json").exists() and "storage_location" in (r := json.loads(f.read_text(encoding="utf-8"))):
            out[k] = bool(re.fullmatch("[1-8](번 칸)?", r["storage_location"] or ""))  # any other number is not on the rail
    return out


def garments(taken=()):
    """{key: folder} from the cache (no network); taken: names already used on this PC"""
    return {k: CACHE / i for k, i in ids().items() if k not in taken and (CACHE / i).is_dir()}


def pull(taken=()):
    """refresh the cache from the DB -> number of garments; raises on network / key trouble (the old cache stays)"""
    _, _, user = env()
    rows = _get(f"/rest/v1/{TABLE}", params={"select": "*", "user_id": f"eq.{user}"}).json()
    CACHE.mkdir(exist_ok=True)
    keys, cols = {}, set().union(*(r.keys() for r in rows)) if rows else columns()
    for r in rows:
        d, meta = CACHE / r["id"], CACHE / r["id"] / "row.json"
        old = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
        if old.get("image_sha256") != r.get("image_sha256") or not list(d.glob("front.*")):
            img = _get(f"/storage/v1/object/{r['image_bucket']}/{r['image_path']}").content
            d.mkdir(exist_ok=True)
            for p in d.glob("front.*"):
                p.unlink()
            (d / ("front" + Path(r["image_path"]).suffix.lower())).write_bytes(img)
        meta.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        name = r.get("name") or r["id"][:8]
        keys[name if name not in keys and name not in taken else f"{name}·{r['id'][:4]}"] = r["id"]
    for d in CACHE.iterdir():  # gone from the DB: its photos go too (hand-added back/side with it)
        if d.is_dir() and d.name not in keys.values():
            shutil.rmtree(d)
    (CACHE / "ids.json").write_text(json.dumps(keys, ensure_ascii=False, indent=1), encoding="utf-8")
    (CACHE / "columns.json").write_text(json.dumps(sorted(cols)), encoding="utf-8")
    return len(keys)


def push(e):
    """e: a move from track.Track.move. -> the columns written to the DB ([] if it is not a DB garment or the DB is off)"""
    i = ids().get(e["item"])
    if not (on() and i):
        return []
    want = {**({"storage_location": None} if e["action"] == "out" else {}),  # 입고: place() writes the slot once it is paired
            "location_verified_at": datetime.fromtimestamp(e["end"]).astimezone().isoformat(),
            "last_action": e["action"], "last_move_started_at": datetime.fromtimestamp(e["start"]).astimezone().isoformat(),
            "match_p": e["p"], "move_crop": e.get("crop")}
    return _write(i, e["item"], want)


def place(item, slot):
    """the inside camera saw garment `item` hung on rail slot `slot` (1-8; pair.py) -> clothes.storage_location, the slot
    camweb's LED lights. -> the columns written ([] if it is not a DB garment or the DB is off)"""
    i = ids().get(item)
    return _write(i, item, {"storage_location": str(slot)}) if on() and i else []


def _write(i, item, want):
    cols = columns()
    db = {k: v for k, v in want.items() if k in cols}
    rest = {k: v for k, v in want.items() if k not in cols}
    if db:
        _get(f"/rest/v1/{TABLE}", method="PATCH", params={"id": f"eq.{i}"}, json=db, headers={"Prefer": "return=minimal"})
        if (f := CACHE / i / "row.json").exists():  # so the next start (no network: no pull) begins where this left it
            f.write_text(json.dumps({**json.loads(f.read_text(encoding="utf-8")), **db}, ensure_ascii=False, indent=1), encoding="utf-8")
    if rest:
        with LOCAL.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": i, "item": item, **rest}, ensure_ascii=False) + "\n")
    return sorted(db)
