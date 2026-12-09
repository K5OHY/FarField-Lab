"""The collector's archive of finished days: each night, just after RBN publishes a UTC day's history file, the collector downloads it once and sorts it,
so FarField Lab can ask for one callsign's spots on one day (a few kilobytes) instead of downloading the whole day (20 to 60 MB) and searching it.

For each day it keeps:
  * every spot of the day, sorted by the callsign that was spotted (the file's own lines, unchanged), in one file of small compressed pieces, one piece for
    each callsign, with an index of where each piece is;
  * which skimmers were listening: every (band, 15-minute slot, skimmer callsign without its -# suffix) that spotted anyone (the older table, kept for apps that
    still ask for it), and the same with each receiver kept apart (W1AW-1 and W1AW-2 are two), the table the Log page now uses.

It keeps KEEP_DAYS days and, the first time it runs, fills in the last BACKFILL_DAYS days (RBN keeps its daily files for years). Days it cannot get yet
(RBN has not published them) are tried again later. Python's own library only: no extra packages.
"""
import csv
import io
import os
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

RBN_URL = "https://data.reversebeacon.net/rbn_history/{day}.zip"
USER_AGENT = "FarField-Lab collector (personal project)"
KEEP_DAYS = 31              # about a month
BACKFILL_DAYS = 31          # filled in the first time, so a log from the last month opens quickly at once
BUCKETS = 64                # the day is split into this many temporary files while it is sorted, so the sorting never holds the whole day in memory
SLOT_MIN = 15
READY_AFTER = timedelta(minutes=10)     # RBN makes a day's file a couple of minutes after the day ends; this leaves room
CHECK_EVERY = 1800          # seconds between looks for a new day
BETWEEN_DAYS = 20           # seconds of rest between two days being filled in, so the machine stays responsive

# The same bands as the app's rbn_data.BAND_RANGES_KHZ, used only for a file with no band column.
BAND_RANGES_KHZ = [("2200m", 135, 138), ("630m", 472, 479), ("160m", 1800, 2000), ("80m", 3500, 4000), ("60m", 5300, 5500), ("40m", 7000, 7300),
                   ("30m", 10100, 10150), ("20m", 14000, 14350), ("17m", 18068, 18168), ("15m", 21000, 21450), ("12m", 24890, 24990), ("10m", 28000, 29700),
                   ("6m", 50000, 54000), ("4m", 69900, 70500), ("2m", 144000, 148000), ("70cm", 420000, 450000), ("23cm", 1240000, 1300000)]


def band_of(freq):
    try:
        freq = float(freq)
    except (TypeError, ValueError):
        return "unknown"
    for name, lo, hi in BAND_RANGES_KHZ:
        if lo <= freq <= hi:
            return name
    return "unknown"


def receiver_call(call):
    """A skimmer's whole callsign: W1AW-1 and W1AW-2 are two receivers, each with its own reports."""
    return str(call).strip().upper()


def base_call(call):
    """A skimmer's callsign without its '-#' suffix, as the app's log_check._base makes it."""
    return str(call).split("-")[0].upper()


def slot_of(stamp):
    """The start of the 15-minute slot of an RBN time such as '2026-11-14 13:52:07', as '2026-11-14 13:45:00', or None when it is not one."""
    if len(stamp) < 16 or stamp[13] != ":":
        return None
    try:
        minute = int(stamp[14:16])
    except ValueError:
        return None
    return f"{stamp[:14]}{minute - minute % SLOT_MIN:02d}:00"


def _fields(line):
    """The comma-separated fields of one line of the day's file (RBN writes no quotes; a line with one is read properly)."""
    return next(csv.reader([line])) if '"' in line else line.rstrip("\r\n").split(",")


class Archive:
    """The days kept, in one folder: index.db says where each callsign's piece of each day is, and <day>.blk holds the pieces."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        db = self._db()
        db.execute("create table if not exists days (day text primary key, header text, spots integer, callsigns integer, bytes integer, made text)")
        db.execute("create table if not exists blocks (day text, dx text, offset integer, length integer, n integer, primary key (day, dx))")
        db.execute("create table if not exists listening (day text primary key, data blob)")
        db.execute("create table if not exists receivers (day text primary key, data blob)")
        db.commit()
        db.close()

    def _db(self):
        db = sqlite3.connect(str(self.folder / "index.db"), timeout=30)
        db.execute("pragma journal_mode=wal")
        return db

    # ------------------------------------------------------------------------------------------------------------- making a day

    def has(self, day):
        db = self._db()
        try:
            return db.execute("select 1 from days where day = ?", (day,)).fetchone() is not None
        finally:
            db.close()

    def has_receivers(self, day):
        db = self._db()
        try:
            return db.execute("select 1 from receivers where day = ?", (day,)).fetchone() is not None
        finally:
            db.close()

    def days(self):
        db = self._db()
        try:
            return [d for (d,) in db.execute("select day from days order by day")]
        finally:
            db.close()

    def build(self, day, zip_path):
        """Sorts one day's RBN file (a path to the zip) into the archive. Returns (spots, callsigns). Raises ValueError when the file is not what is expected."""
        work = self.folder / f"tmp-{day}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        try:
            with zipfile.ZipFile(zip_path) as z:
                name = next((n for n in z.namelist() if n.endswith(".csv")), None)
                if name is None:
                    raise ValueError("no CSV file in the zip")
                with io.TextIOWrapper(z.open(name), encoding="utf-8", errors="replace", newline="") as f:
                    header = f.readline()
                    cols = [c.strip() for c in _fields(header)]
                    if "dx" not in cols:
                        raise ValueError("the file has no dx column")
                    i_dx, i_call, i_date = cols.index("dx"), cols.index("callsign") if "callsign" in cols else None, cols.index("date") if "date" in cols else None
                    i_band, i_freq = (cols.index("band") if "band" in cols else None), (cols.index("freq") if "freq" in cols else None)
                    outs = [open(work / f"{b}.txt", "w", encoding="utf-8", newline="") for b in range(BUCKETS)]
                    listening, receivers, spots = set(), set(), 0
                    try:
                        for line in f:
                            if not line.strip():
                                continue
                            parts = _fields(line)
                            if len(parts) <= i_dx:
                                continue
                            dx = parts[i_dx]
                            if not line.endswith("\n"):
                                line += "\n"
                            outs[zlib.crc32(dx.encode("utf-8")) % BUCKETS].write(line)
                            spots += 1
                            if i_call is not None and i_date is not None and len(parts) > max(i_call, i_date):
                                call, stamp = parts[i_call], parts[i_date]
                                band = parts[i_band] if i_band is not None and len(parts) > i_band else ""
                                if i_band is None:                     # as the app does for a file with no band column: from the frequency
                                    band = band_of(parts[i_freq]) if i_freq is not None and len(parts) > i_freq else "unknown"
                                slot = slot_of(stamp)
                                if call and band and band != "unknown" and slot:
                                    listening.add((band, slot, base_call(call)))
                                    receivers.add((band, slot, receiver_call(call)))
                    finally:
                        for o in outs:
                            o.close()
            part = self.folder / f"{day}.blk.part"
            blocks, offset = [], 0
            with open(part, "wb") as out:
                for b in range(BUCKETS):
                    groups = {}
                    with open(work / f"{b}.txt", encoding="utf-8", newline="") as f:
                        for line in f:
                            groups.setdefault(_fields(line)[i_dx], []).append(line)
                    for dx in sorted(groups):
                        data = zlib.compress("".join(groups[dx]).encode("utf-8"), 6)
                        out.write(data)
                        blocks.append((day, dx, offset, len(data), len(groups[dx])))
                        offset += len(data)
            table = "band,slot,b\n" + "".join(f"{band},{slot},{call}\n" for band, slot, call in sorted(listening))
            with self.lock:
                os.replace(part, self.folder / f"{day}.blk")
                db = self._db()
                try:
                    db.execute("delete from blocks where day = ?", (day,))
                    db.executemany("insert into blocks values (?,?,?,?,?)", blocks)
                    db.execute("insert or replace into listening values (?, ?)", (day, zlib.compress(table.encode("utf-8"), 6)))
                    db.execute("insert or replace into receivers values (?, ?)", (day, _table(receivers)))
                    db.execute("insert or replace into days values (?,?,?,?,?,?)", (day, header.rstrip("\r\n"), spots, len(blocks), offset,
                                                                                    datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
                    db.commit()
                finally:
                    db.close()
            return spots, len(blocks)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def add_receivers(self, day, zip_path):
        """Adds the table of receivers (each kept apart) to a day kept before there was one, from its RBN file, without sorting the day's spots again. Returns the rows."""
        receivers = set()
        with zipfile.ZipFile(zip_path) as z:
            name = next((n for n in z.namelist() if n.endswith(".csv")), None)
            if name is None:
                raise ValueError("no CSV file in the zip")
            with io.TextIOWrapper(z.open(name), encoding="utf-8", errors="replace", newline="") as f:
                cols = [c.strip() for c in _fields(f.readline())]
                if "callsign" not in cols or "date" not in cols:
                    raise ValueError("the file has no callsign or date column")
                i_call, i_date = cols.index("callsign"), cols.index("date")
                i_band, i_freq = (cols.index("band") if "band" in cols else None), (cols.index("freq") if "freq" in cols else None)
                for line in f:
                    parts = _fields(line)
                    if len(parts) <= max(i_call, i_date):
                        continue
                    call, stamp = parts[i_call], parts[i_date]
                    band = parts[i_band] if i_band is not None and len(parts) > i_band else ""
                    if i_band is None:
                        band = band_of(parts[i_freq]) if i_freq is not None and len(parts) > i_freq else "unknown"
                    slot = slot_of(stamp)
                    if call and band and band != "unknown" and slot:
                        receivers.add((band, slot, receiver_call(call)))
        with self.lock:
            db = self._db()
            try:
                db.execute("insert or replace into receivers values (?, ?)", (day, _table(receivers)))
                db.commit()
            finally:
                db.close()
        return len(receivers)

    # ------------------------------------------------------------------------------------------------------------- answering

    def spots_csv(self, day, call):
        """The day's spots of one callsign as CSV text with the file's own header (no rows when it was not spotted that day), or None when the day is not kept."""
        db = self._db()
        try:
            head = db.execute("select header from days where day = ?", (day,)).fetchone()
            if head is None:
                return None
            where = db.execute("select offset, length from blocks where day = ? and dx = ?", (day, call)).fetchone()
        finally:
            db.close()
        if where is None:
            return head[0] + "\n"
        with open(self.folder / f"{day}.blk", "rb") as f:
            f.seek(where[0])
            return head[0] + "\n" + zlib.decompress(f.read(where[1])).decode("utf-8")

    def listening_csv(self, day):
        """The day's table of which skimmers were listening (band, slot, b) as CSV text, or None when the day is not kept."""
        db = self._db()
        try:
            row = db.execute("select data from listening where day = ?", (day,)).fetchone()
        finally:
            db.close()
        return None if row is None else zlib.decompress(row[0]).decode("utf-8")

    def receivers_csv(self, day):
        """The day's table of which receivers were listening (band, slot, b; each receiver apart) as CSV text, or None when the day has none yet."""
        db = self._db()
        try:
            row = db.execute("select data from receivers where day = ?", (day,)).fetchone()
        finally:
            db.close()
        return None if row is None else zlib.decompress(row[0]).decode("utf-8")

    def summary(self):
        db = self._db()
        try:
            n, oldest, newest, size = db.execute("select count(*), min(day), max(day), coalesce(sum(bytes), 0) from days").fetchone()
        finally:
            db.close()
        return {"days": n, "oldest": oldest, "newest": newest, "megabytes": round(size / 1e6, 1)}

    def prune(self, keep_days=KEEP_DAYS, today=None):
        """Forgets the days older than `keep_days` before today (UTC), and any half-made leftovers."""
        today = today or datetime.now(timezone.utc).date()
        cut = (today - timedelta(days=keep_days)).strftime("%Y%m%d")
        with self.lock:
            db = self._db()
            try:
                old = [d for (d,) in db.execute("select day from days where day < ?", (cut,))]
                for d in old:
                    db.execute("delete from blocks where day = ?", (d,))
                    db.execute("delete from listening where day = ?", (d,))
                    db.execute("delete from receivers where day = ?", (d,))
                    db.execute("delete from days where day = ?", (d,))
                db.commit()
            finally:
                db.close()
            for d in old:
                (self.folder / f"{d}.blk").unlink(missing_ok=True)
            for leftover in list(self.folder.glob("*.part")) + list(self.folder.glob("tmp-*")):
                if leftover.is_dir():
                    shutil.rmtree(leftover, ignore_errors=True)
                else:
                    leftover.unlink(missing_ok=True)
        return old


def _table(rows):
    """(band, slot, callsign) rows as compressed CSV text with the header band,slot,b."""
    return zlib.compress(("band,slot,b\n" + "".join(f"{band},{slot},{call}\n" for band, slot, call in sorted(rows))).encode("utf-8"), 6)


def download(day, folder, timeout=300):
    """RBN's file for one day (YYYYMMDD) saved in `folder`; returns its path, or None when RBN has no file for that day yet."""
    path = Path(folder) / f"{day}.zip.part"
    req = urllib.request.Request(RBN_URL.format(day=day), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(path, "wb") as out:
            shutil.copyfileobj(resp, out, 1 << 20)
    except urllib.error.HTTPError as exc:
        path.unlink(missing_ok=True)
        if exc.code == 404:
            return None
        raise
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if not zipfile.is_zipfile(path):            # a busy page instead of the file: not kept, tried again later
        path.unlink(missing_ok=True)
        raise ValueError(f"RBN sent something that is not its file for {day}")
    return path


def wanted_days(now=None, backfill=BACKFILL_DAYS):
    """The finished UTC days that should be kept, newest first: yesterday (once RBN has had time to make its file) and the days before it."""
    now = now or datetime.now(timezone.utc)
    newest = (now - READY_AFTER).date() - timedelta(days=1)
    return [(newest - timedelta(days=i)).strftime("%Y%m%d") for i in range(backfill)]


class Archiver(threading.Thread):
    """Fills the archive in the background: every half hour it looks for days that should be kept and are not, downloads and sorts them one at a time
    (newest first), and forgets the days that have grown too old. A day RBN has not published yet, or one that failed, is tried again next time."""

    def __init__(self, archive, keep_days=KEEP_DAYS, backfill=BACKFILL_DAYS, log=print):
        super().__init__(daemon=True, name="archiver")
        self.archive, self.keep_days, self.backfill, self.log = archive, keep_days, min(backfill, keep_days), log
        self.stop = threading.Event()
        self.last_problem = ""

    def run_once(self, now=None):
        """One pass: fills in what is missing and prunes. Returns the days it added."""
        added = []
        for day in wanted_days(now, self.backfill):
            if self.stop.is_set():
                break
            kept = self.archive.has(day)
            if kept and self.archive.has_receivers(day):
                continue
            path = None
            try:
                started = time.time()
                path = download(day, self.archive.folder)
                if path is None:
                    continue                      # not published yet
                if kept:                          # a day kept before the receivers table: add it, leave the sorted spots as they are
                    rows = self.archive.add_receivers(day, path)
                    self.log(f"receivers added to {day}: {rows:,} rows in {time.time() - started:.0f} s")
                else:
                    spots, calls = self.archive.build(day, path)
                    added.append(day)
                    self.log(f"archived {day}: {spots:,} spots of {calls:,} callsigns in {time.time() - started:.0f} s")
            except Exception as exc:              # the network, RBN or a bad file: try again next time
                self.last_problem = f"{day}: {type(exc).__name__}: {exc}"
                self.log(f"archive problem {self.last_problem}")
            finally:
                if path is not None:
                    Path(path).unlink(missing_ok=True)
            if self.stop.wait(BETWEEN_DAYS):
                break
        self.archive.prune(self.keep_days)
        return added

    def run(self):
        while not self.stop.is_set():
            try:
                self.run_once()
            except Exception as exc:
                self.last_problem = f"{type(exc).__name__}: {exc}"
                self.log(f"archive problem {self.last_problem}")
            if self.stop.wait(CHECK_EVERY):
                break
