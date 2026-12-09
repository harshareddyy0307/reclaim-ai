"""SQLite online hot backup and integrity-verified restore utility."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import tempfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sqlite_integrity(path: Path) -> bool:
    conn = sqlite3.connect(str(path))
    try:
        res = conn.execute("PRAGMA integrity_check").fetchone()
        return bool(res and res[0] == "ok")
    finally:
        conn.close()


def backup_database(source_db: Path, dest_db: Path) -> str:
    if not source_db.is_file():
        raise FileNotFoundError(f"Source database not found: {source_db}")
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(source_db))
    dst = sqlite3.connect(str(dest_db))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    if not verify_sqlite_integrity(dest_db):
        dest_db.unlink(missing_ok=True)
        raise RuntimeError("Backup failed SQLite integrity check")
    digest = sha256_file(dest_db)
    dest_db.with_suffix(dest_db.suffix + ".sha256").write_text(f"{digest}  {dest_db.name}\n", encoding="utf-8")
    return digest


def restore_database(backup_db: Path, target_db: Path) -> None:
    if not backup_db.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_db}")
    checksum_file = backup_db.with_suffix(backup_db.suffix + ".sha256")
    if checksum_file.is_file():
        expected = checksum_file.read_text(encoding="utf-8").strip().split()[0]
        actual = sha256_file(backup_db)
        if actual != expected:
            raise ValueError("Backup checksum mismatch; aborting restore.")
    if not verify_sqlite_integrity(backup_db):
        raise ValueError("Backup failed integrity check; aborting restore.")
    target_db.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(target_db.parent), delete=False, suffix=".tmp") as tmp:
        tmp_path = Path(tmp.name)
    shutil.copy2(backup_db, tmp_path)
    tmp_path.replace(target_db)


def main() -> None:
    parser = argparse.ArgumentParser(description="ReclaimAI SQLite backup and recovery utility")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--db", required=True, type=Path)
    b.add_argument("--out", required=True, type=Path)
    r = sub.add_parser("restore")
    r.add_argument("--backup", required=True, type=Path)
    r.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    if args.cmd == "backup":
        digest = backup_database(args.db, args.out)
        print(f"Backup verified: {args.out} (sha256={digest})")
    elif args.cmd == "restore":
        restore_database(args.backup, args.target)
        print(f"Restored verified backup to {args.target}")


if __name__ == "__main__":
    main()
