"""Read and append short, project-local lessons. No external services or dependencies."""

import argparse
import json
import os
import re
import stat
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

FIELDS = ("cue", "action", "before", "after", "check", "scope", "confidence")
IDENTIFIER = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
PRIVATE = re.compile(
    r"(?i)(?:-----BEGIN .*PRIVATE KEY|(?:password|api[_-]?key|token|secret|密码|密钥)\s*[:=]\s*\S"
    r"|bearer\s+\S+|https?://[^/\s]+@|(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,})"
)


def validate(entry):
    if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
        raise ValueError("Invalid lesson format.")
    if not IDENTIFIER.fullmatch(entry["id"]):
        raise ValueError("Invalid lesson ID.")
    status = entry.get("status")
    if status == "active":
        keys = FIELDS
        if entry.get("confidence") not in ("medium", "high"):
            raise ValueError("Use medium or high confidence.")
        if entry.get("before") == entry.get("after"):
            raise ValueError("No observable contrast. Keep this observation session-only.")
    elif status == "retired":
        keys = ("reason",)
    else:
        raise ValueError("Unknown status.")
    if set(entry) != {"id", "rev", "status", "at", *keys}:
        raise ValueError("Unexpected lesson fields.")
    for key in (*keys, "at"):
        value = entry[key]
        if not isinstance(value, str) or not (0 < len(value.strip()) <= 400 and value.isprintable()):
            raise ValueError("Use short, nonempty, single-line fields (max 400 characters).")
        if PRIVATE.search(value):
            raise ValueError("Possible sensitive material. Redact before saving.")


def store_path(project):
    if not project.is_absolute() or not project.is_dir():
        raise ValueError("Specify an existing absolute project directory.")
    root = project.resolve(strict=True)
    if root == root.parent or root == Path.home().resolve():
        raise ValueError("Use a specific project, not a volume or home directory.")
    folder = root / ".harness2"
    path = folder / "lessons.jsonl"
    for item in (folder, path, folder / ".gitignore"):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Linked storage is not supported. Keep lessons inside this project.")
        if item != folder and (not stat.S_ISREG(info.st_mode) or info.st_nlink > 1):
            raise ValueError("Expected a regular, unshared local file.")
    return path


@contextmanager
def writer(path):
    path.parent.mkdir(exist_ok=True)
    # Keep private records out of normal Git staging without editing project rules.
    ignore = path.parent / ".gitignore"
    try:
        with ignore.open("x", encoding="utf-8") as f:
            f.write("*\n")
    except FileExistsError:
        pass
    patterns = ignore.read_text(encoding="utf-8").splitlines()
    if not patterns or patterns[-1] != "*":
        raise ValueError("Existing .harness2/.gitignore does not exclude all records.")
    with path.open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield f
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def read(f):
    history = {}
    for n, line in enumerate(f, 1):
        try:
            row = json.loads(line.decode("utf-8"))
            validate(row)
            versions = history.setdefault(row["id"], [])
            if not line.endswith(b"\n"):
                raise ValueError
            if type(row["rev"]) is not int or row["rev"] != len(versions) + 1:
                raise ValueError
            versions.append(row)
        except (ValueError, TypeError, RecursionError):
            raise ValueError(f"Invalid record on line {n}. Inspect locally before continuing.") from None
    return history


def run(args):
    path = store_path(args.project)
    if args.command in ("find", "history"):
        data = {}
        if path.exists():
            with path.open("rb") as f:
                data = read(f)
        if args.command == "history":
            return data.get(args.id, [])
        terms = {term.strip().casefold() for term in args.terms if term.strip()}
        hits = []
        for versions in data.values():
            row = versions[-1]
            if row["status"] != "active":
                continue
            body = " ".join(row[key] for key in ("id", *FIELDS)).casefold()
            score = sum(term in body for term in terms)
            if score or not terms:
                hits.append((score, row))
        hits.sort(key=lambda hit: (hit[0], hit[1]["at"]), reverse=True)
        return [row for _, row in hits[:3]]

    active = args.command == "put"
    if args.expect < 0 or (not path.exists() and (args.expect or not active)):
        raise ValueError("No matching revision. Check history first.")
    fields = FIELDS if active else ("reason",)
    entry = {key: getattr(args, key).strip() for key in fields}
    entry.update(
        id=args.id, status="active" if active else "retired", rev=args.expect + 1,
        at=datetime.now(timezone.utc).isoformat(),
    )
    validate(entry)
    with writer(path) as f:
        versions = read(f).get(args.id, [])
        if len(versions) != args.expect:
            raise ValueError("Revision conflict. Read history and reconcile before writing.")
        if not active and (not versions or versions[-1]["status"] == "retired"):
            raise ValueError("No active lesson to retire.")
        if versions and all(versions[-1].get(k) == entry[k] for k in fields):
            return versions[-1]
        f.seek(0, os.SEEK_END)
        f.write((json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        f.flush()
        return entry


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", required=True, type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("find").add_argument("terms", nargs="*")
    sub.add_parser("history").add_argument("id")
    put = sub.add_parser("put", allow_abbrev=False)
    retire = sub.add_parser("retire", allow_abbrev=False)
    for command in (put, retire):
        command.add_argument("id")
        command.add_argument("--expect", type=int, required=True, help="Current revision, 0 for new")
    put.add_argument(
        "--verified", action="store_true", required=True, help="Confirm a real comparison was checked"
    )
    for key in FIELDS:
        put.add_argument("--" + key, required=True)
    retire.add_argument("--reason", required=True)
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    except OSError as exc:
        parser.exit(2, f"Storage busy or unavailable ({exc.errno}). Check the project path.\n")


if __name__ == "__main__":
    main()
