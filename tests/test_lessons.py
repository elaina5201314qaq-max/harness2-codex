import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "harness2-codex"
    / "scripts"
    / "lessons.py"
)


class LessonsCliTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name) / "example-project"
        self.project.mkdir()

    def cli(self, *args, project=None):
        return subprocess.run(
            [
                sys.executable, "-B", "-X", "utf8", str(SCRIPT),
                "--project", str(project or self.project), *args,
            ],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )

    def read_json(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def put(self, lesson_id="refresh-schema", *, expect=0, verified=True,
            project=None, **overrides):
        fields = {
            "cue": "SQLite 索引验收",
            "action": "Refresh the schema before querying the index.",
            "before": "The query used a stale index.",
            "after": "The query used the current index.",
            "check": "Run the index regression check.",
            "scope": "Schema maintenance",
            "confidence": "high",
        }
        fields.update(overrides)
        args = ["put", lesson_id, "--expect", str(expect)]
        if verified:
            args.append("--verified")
        for field, value in fields.items():
            args.extend((f"--{field}", value))
        return self.cli(*args, project=project)

    def test_empty_find_has_no_side_effects(self):
        self.assertEqual(self.read_json(self.cli("find")), [])
        self.assertEqual(list(self.project.iterdir()), [])

    def test_find_matches_substrings_and_isolates_projects(self):
        other = self.project.parent / "other-project"
        other.mkdir()
        self.read_json(self.put())
        self.read_json(self.put(project=other, cue="SQLite 日志清理"))

        results = self.read_json(self.cli("find", "qLiTe"))
        self.assertEqual([lesson["cue"] for lesson in results], ["SQLite 索引验收"])
        results = self.read_json(self.cli("find", "索引"))
        self.assertEqual([lesson["id"] for lesson in results], ["refresh-schema"])
        self.assertEqual(self.read_json(self.cli("find", "索引", project=other)), [])
        self.assertEqual(self.read_json(self.cli("find", "日志")), [])

    def test_default_find_limit(self):
        for index in range(4):
            self.read_json(self.put(f"index-check-{index}"))

        self.assertEqual(len(self.read_json(self.cli("find"))), 3)

    def test_update_deduplication_and_stale_revision(self):
        first = self.read_json(self.put())
        self.assertEqual((first["id"], first["rev"]), ("refresh-schema", 1))
        updated = self.read_json(self.put(expect=1, cue="Rebuild index"))
        self.assertEqual(updated["rev"], 2)
        duplicate = self.read_json(self.put(expect=2, cue="Rebuild index"))
        self.assertEqual(duplicate["rev"], 2)

        stale = self.put(expect=1, cue="Stale update")
        self.assertNotEqual(stale.returncode, 0)
        history = self.read_json(self.cli("history", "refresh-schema"))
        self.assertEqual([lesson["rev"] for lesson in history], [1, 2])
        self.assertEqual(self.read_json(self.cli("find", "SQLite")), [])
        results = self.read_json(self.cli("find", "Rebuild"))
        self.assertEqual([lesson["rev"] for lesson in results], [2])

    def test_retire_hides_lesson_and_preserves_history(self):
        self.read_json(self.put(confidence="medium"))
        stale = self.cli("retire", "refresh-schema", "--expect", "0",
                         "--reason", "Stale revision")
        self.assertNotEqual(stale.returncode, 0)
        retired = self.read_json(self.cli(
            "retire", "refresh-schema", "--expect", "1",
            "--reason", "The old schema was removed.",
        ))
        self.assertEqual((retired["rev"], retired["status"]), (2, "retired"))
        self.assertEqual(self.read_json(self.cli("find", "索引")), [])
        history = self.read_json(self.cli("history", "refresh-schema"))
        self.assertEqual(
            [(lesson["id"], lesson["rev"], lesson["status"]) for lesson in history],
            [("refresh-schema", 1, "active"), ("refresh-schema", 2, "retired")],
        )

        restored = self.read_json(self.put(expect=2, confidence="medium"))
        self.assertEqual((restored["rev"], restored["status"]), (3, "active"))
        self.assertEqual(self.read_json(self.cli("find", "索引")), [restored])

    def test_ignores_records_and_rejects_conflicting_rules(self):
        self.read_json(self.put())
        folder = self.project / ".harness2"
        ignore = folder / ".gitignore"
        self.assertEqual(ignore.read_text(encoding="utf-8").strip(), "*")
        ignore.write_text("*\n!lessons.jsonl\n", encoding="utf-8")
        self.assertNotEqual(self.put("other").returncode, 0)
        self.assertEqual(self.read_json(self.cli("history", "other")), [])

    def test_sensitive_field_rejected_before_storage(self):
        result = self.put(cue="password=example-only")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("example-only", result.stdout + result.stderr)
        self.assertFalse((self.project / ".harness2").exists())

    def test_corrupted_record_blocks_writes_without_echoing_data(self):
        self.read_json(self.put())
        ledger = self.project / ".harness2" / "lessons.jsonl"
        marker = "opaque-example-value"
        with ledger.open("ab") as file:
            file.write(f'{{"example":"{marker}"\n'.encode("utf-8"))
        original = ledger.read_bytes()

        results = {
            "put": self.put(expect=1, cue="Rebuild index"),
            "retire": self.cli(
                "retire", "refresh-schema", "--expect", "1",
                "--reason", "Schema removed",
            ),
        }
        for command, result in results.items():
            with self.subTest(command=command):
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(marker, result.stdout + result.stderr)
        self.assertEqual(ledger.read_bytes(), original)

    def test_put_requires_verification_and_changed_outcome(self):
        results = {
            "unverified": self.put(verified=False),
            "unchanged": self.put(
                "unchanged-outcome", before="Same outcome.", after="Same outcome."
            ),
        }
        for case, result in results.items():
            with self.subTest(case=case):
                self.assertNotEqual(result.returncode, 0)

        self.assertEqual(self.read_json(self.cli("find")), [])


if __name__ == "__main__":
    unittest.main()
