"""Generation history (SQLite) and application-owned image files.

This is the engine's source of truth for what was generated. Forge's params.txt is
never read or written by the engine.

Files: data/outputs/YYYY-MM-DD/<job_id>.png and <job_id>.json (sidecar metadata).
Files are created with exclusive mode ('xb'), so an existing file can never be overwritten.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
import uuid
from pathlib import Path

from engine.paths import ensure, history_db, outputs_dir

SCHEMA_VERSION = 1  # kept for the meta row; the real schema version is PRAGMA user_version

_DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS generations (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  status TEXT NOT NULL,            -- pending | assisting | generating | done | failed | cancelled | interrupted
  description TEXT,
  preset TEXT,
  intent_json TEXT,
  recommendations_json TEXT,
  positive TEXT,
  negative TEXT,
  checkpoint TEXT,
  modules_json TEXT,
  loras_json TEXT,
  sampler TEXT,
  scheduler TEXT,
  cfg_scale REAL,
  shift REAL,
  steps INTEGER,
  seed INTEGER,
  width INTEGER,
  height INTEGER,
  settings_json TEXT,              -- full resolved settings + provenance
  image_path TEXT,
  sidecar_path TEXT,
  infotext TEXT,
  forge_json TEXT,                 -- which Forge instance, owned?, params.txt behaviour
  timings_json TEXT,
  arbiter_json TEXT,
  error_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_gen_created ON generations(created_at);
"""

_JSON_COLS = {"intent", "recommendations", "modules", "loras", "settings", "forge", "timings", "arbiter", "error"}


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _migrate_v1(c: sqlite3.Connection) -> None:
    """Baseline schema (engine 0.3.0). Idempotent, so databases created before migrations existed adopt it as-is."""
    c.executescript(_DDL)
    c.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', '1')")


def _migrate_v2(c: sqlite3.Connection) -> None:
    """Stage 4: what kind of entry a row is (generated / imported / upscale / inpaint / img2img), which image it was
    made from, and a hash of imported images (so the same picture isn't imported twice). Backfilled from settings."""
    cols = {r[1] for r in c.execute("PRAGMA table_info(generations)")}
    for col in ("kind", "source_id", "content_sha256"):
        if col not in cols:
            c.execute(f"ALTER TABLE generations ADD COLUMN {col} TEXT")
    for rid, sj in c.execute("SELECT id, settings_json FROM generations").fetchall():
        try:
            s = json.loads(sj) if sj else {}
        except ValueError:
            s = {}
        mode = s.get("mode") if isinstance(s, dict) else None
        src = s.get("source_history_id") if isinstance(s, dict) else None
        kind = {"img2img": "img2img", "inpaint": "inpaint", "upscale": "upscale"}.get(mode, "generated")
        c.execute("UPDATE generations SET kind=?, source_id=? WHERE id=?", (kind, src, rid))
    c.execute("CREATE INDEX IF NOT EXISTS ix_gen_source ON generations(source_id)")


# Ordered (version, migration). Append only; never edit a released migration.
MIGRATIONS: list[tuple[int, callable]] = [(1, _migrate_v1), (2, _migrate_v2)]


class History:
    def __init__(self, db_path: Path | None = None, out_dir: Path | None = None):
        self.db_path = db_path or history_db()
        self.out_dir = out_dir or outputs_dir()
        ensure(self.db_path.parent)
        had_data = self.db_path.exists() and self.db_path.stat().st_size > 0
        self.migrated_from = self._migrate(backup=had_data)
        self._remember_root(self.out_dir)

    # ---- schema ---------------------------------------------------------------
    def schema_version(self) -> int:
        with self._conn() as c:
            return c.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self, *, backup: bool) -> int:
        """Bring the database to the newest schema. A database from a NEWER app is refused, never downgraded.
        Before upgrading a database that already holds data, a copy is kept next to it (history.sqlite3.bak-v<old>)."""
        target = MIGRATIONS[-1][0]
        current = self.schema_version()
        if current > target:
            from engine.errors import ConfigError  # noqa: PLC0415
            raise ConfigError(f"The history database was made by a newer version of the app (schema {current}, "
                              f"this version knows {target}).", hint="Update the app, or move the database aside.")
        if current == target:
            return current
        if backup:
            import shutil  # noqa: PLC0415
            bak = self.db_path.with_name(f"{self.db_path.name}.bak-v{current}")
            if not bak.exists():
                shutil.copy2(self.db_path, bak)
        for version, fn in MIGRATIONS:
            if version > current:
                with self._conn() as c:
                    fn(c)
                    c.execute(f"PRAGMA user_version = {int(version)}")
        return current

    # ---- which folders hold this app's images (an image path outside all of them is never served) ----------
    def _remember_root(self, root: Path) -> None:
        roots = self.output_roots()
        r = str(Path(root).resolve())
        if r not in roots:
            with self._conn() as c:
                c.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('output_roots', ?)", (json.dumps(roots + [r]),))

    def output_roots(self) -> list[str]:
        with self._conn() as c:
            row = c.execute("SELECT value FROM meta WHERE key='output_roots'").fetchone()
        return json.loads(row[0]) if row else []

    def is_own_image(self, path: str | Path) -> bool:
        """True only for an existing .png inside a folder this app wrote images to (current or earlier)."""
        try:
            p = Path(path).resolve()
        except (OSError, ValueError):
            return False
        if p.suffix.lower() != ".png" or not p.is_file():
            return False
        return any(Path(r) in p.parents for r in self.output_roots())

    @contextlib.contextmanager
    def _conn(self):
        """Commit on success, roll back on error, and always close (no lingering file locks on Windows)."""
        c = sqlite3.connect(self.db_path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    def create(self, description: str | None, preset: str | None) -> str:
        jid = dt.datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        t = now_iso()
        with self._conn() as c:
            c.execute("INSERT INTO generations(id, created_at, updated_at, status, description, preset) VALUES (?,?,?,?,?,?)",
                      (jid, t, t, "pending", description, preset))
        return jid

    def update(self, jid: str, **fields) -> None:
        s = fields.get("settings")
        if isinstance(s, dict) and "kind" not in fields and s.get("mode"):
            fields["kind"] = {"img2img": "img2img", "inpaint": "inpaint", "upscale": "upscale", "import": "import"}.get(s["mode"], "generated")
            if s.get("source_history_id"):
                fields.setdefault("source_id", s["source_history_id"])
        cols, vals = [], []
        for k, v in fields.items():
            col = f"{k}_json" if k in _JSON_COLS else k
            if k in _JSON_COLS:
                v = None if v is None else json.dumps(v, ensure_ascii=False, default=str)
            cols.append(f"{col}=?")
            vals.append(v)
        cols.append("updated_at=?")
        vals.append(now_iso())
        with self._conn() as c:
            c.execute(f"UPDATE generations SET {', '.join(cols)} WHERE id=?", (*vals, jid))

    def mark_interrupted(self) -> list[str]:
        """Rows a crashed or killed process left mid-flight are marked 'interrupted' (never silently 'done')."""
        with self._conn() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM generations WHERE status IN ('pending','assisting','generating')")]
            if ids:
                c.execute("UPDATE generations SET status='interrupted', updated_at=? "
                          "WHERE status IN ('pending','assisting','generating')", (now_iso(),))
        return ids

    def get(self, jid: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM generations WHERE id=?", (jid,)).fetchone()
        return self._decode(row) if row else None

    LIST_COLS = ("id, created_at, status, description, preset, width, height, seed, image_path, checkpoint, sampler, "
                 "scheduler, steps, cfg_scale, shift, loras_json, positive, negative, kind, source_id")

    def list(self, limit: int = 20, *, offset: int = 0, q: str | None = None, status: str = "all") -> list[dict]:
        where, args = [], []
        if status == "done":
            where.append("status='done' AND image_path IS NOT NULL")
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(description LIKE ? ESCAPE '\\' OR positive LIKE ? ESCAPE '\\' OR loras_json LIKE ? ESCAPE '\\')")
            args += [like, like, like]
        sql = f"SELECT {self.LIST_COLS} FROM generations" + (" WHERE " + " AND ".join(where) if where else "") + \
              " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"
        with self._conn() as c:
            rows = c.execute(sql, (*args, limit, offset)).fetchall()
        return [self._decode(r) for r in rows]

    def count(self, *, q: str | None = None, status: str = "all") -> int:
        rows = self.list(10**7, q=q, status=status) if q else None
        if rows is not None:
            return len(rows)
        with self._conn() as c:
            sql = "SELECT COUNT(*) FROM generations" + (" WHERE status='done' AND image_path IS NOT NULL" if status == "done" else "")
            return int(c.execute(sql).fetchone()[0])

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict:
        d = dict(row)
        for k in list(d):
            if k.endswith("_json") and d[k] is not None:
                d[k[:-5]] = json.loads(d.pop(k))
            elif k.endswith("_json"):
                d[k[:-5]] = d.pop(k)
        return d

    # ---- import and delete (Stage 4) ------------------------------------------------------------------------
    def import_image(self, png: bytes, *, name: str, original: dict) -> tuple[dict, bool]:
        """Add a picture from the user's computer (already converted to PNG). Returns (row, created).
        The user's own file is never touched: only this PNG copy is stored. Importing the same picture again
        returns the earlier entry instead of a duplicate."""
        import hashlib  # noqa: PLC0415
        from engine.storage.png import verify_png  # noqa: PLC0415
        chk = verify_png(png)
        if not chk.get("ok"):
            from engine.errors import ValidationError  # noqa: PLC0415
            raise ValidationError(f"That picture couldn't be read: {chk.get('error')}")
        sha = hashlib.sha256(png).hexdigest()
        with self._conn() as c:
            row = c.execute("SELECT id FROM generations WHERE kind='import' AND content_sha256=? AND image_path IS NOT NULL",
                            (sha,)).fetchone()
        if row and (r := self.get(row[0])) and r.get("image_path") and Path(r["image_path"]).is_file():
            return r, False
        title = (Path(name).stem or "imported picture")[:120]
        jid = self.create(title, None)
        path = self.save_image(jid, png)
        record = {"id": jid, "mode": "import", "original": original, "image": {"path": str(path), "width": chk["width"],
                  "height": chk["height"], "bytes": len(png)}, "sha256": sha}
        side = self.save_sidecar(jid, path, record)
        self.update(jid, status="done", kind="import", content_sha256=sha, image_path=str(path), sidecar_path=str(side),
                    width=chk["width"], height=chk["height"], settings={"mode": "import", "original": original})
        return self.get(jid), True

    def dependents(self, jid: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT id, kind, description FROM generations WHERE source_id=? AND image_path IS NOT NULL", (jid,)).fetchall()
        return [dict(r) for r in rows]

    def files_of(self, row: dict) -> list[Path]:
        """This entry's own files: image, metadata sidecar, inpaint mask. Only files inside Wumin's output folders."""
        out = []
        img = row.get("image_path")
        cands = [img, row.get("sidecar_path")]
        if img:
            cands.append(str(Path(img).with_name(Path(img).stem + ".mask.png")))
        for c in cands:
            if not c:
                continue
            p = Path(c)
            try:
                rp = p.resolve()
            except (OSError, ValueError):
                continue
            if any(Path(r) in rp.parents for r in self.output_roots()) and p.suffix.lower() in (".png", ".json"):
                out.append(p)
        return list(dict.fromkeys(out))

    def delete(self, jid: str) -> dict:
        """Delete one entry: its files first (missing ones are fine), then the database row."""
        row = self.get(jid)
        if not row:
            from engine.errors import NotFound  # noqa: PLC0415
            raise NotFound("That image isn't in your history.")
        deleted, missing, left = [], [], []
        files = self.files_of(row)
        # the image goes first: if it can't be deleted (open in another program), nothing changes at all
        for i, p in enumerate(files):
            try:
                p.unlink()
                deleted.append(p.name)
            except FileNotFoundError:
                missing.append(p.name)
            except OSError as e:
                if i == 0 and row.get("image_path") and Path(row["image_path"]) == p:
                    from engine.errors import EngineError  # noqa: PLC0415
                    raise EngineError("The image couldn't be deleted (another program may have it open). Nothing was changed.",
                                      details={"error": str(e)}) from None
                left.append(p.name)
        with self._conn() as c:
            c.execute("DELETE FROM generations WHERE id=?", (jid,))
        return {"id": jid, "deleted_files": deleted, "already_missing": missing, "left_behind": left}

    # ---- files --------------------------------------------------------------
    def save_image(self, jid: str, png: bytes, index: int = 0) -> Path:
        day = ensure(self.out_dir / jid[:4] / f"{jid[:4]}-{jid[4:6]}-{jid[6:8]}")
        name = f"{jid}.png" if index == 0 else f"{jid}_{index}.png"
        path = day / name
        with open(path, "xb") as f:  # exclusive: never overwrite
            f.write(png)
        return path

    def save_sidecar(self, jid: str, image_path: Path, record: dict) -> Path:
        path = image_path.with_suffix(".json")
        with open(path, "x", encoding="utf-8") as f:
            json.dump(record, f, indent=2, ensure_ascii=False, default=str)
        return path
