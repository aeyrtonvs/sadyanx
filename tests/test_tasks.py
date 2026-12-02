import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sadyanxlib import tasks  # noqa: E402


class TestTasks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SADYANX_ROOT"] = self.tmp.name

    def tearDown(self):
        os.environ.pop("SADYANX_ROOT", None)
        self.tmp.cleanup()

    def test_roundtrip_and_ids(self):
        body = "## Context\n\nFix #12: total: wrong\n\n## Acceptance criteria\n\n- [ ] npm test passes\n"
        t1 = tasks.create("PROJ-1234: Total rounding", body, type="code", repo="x", jira="PROJ-1234",
                          status="ready", budget_usd=5.0)
        t2 = tasks.create("Something else", "x", type="research", status="draft")
        self.assertEqual((t1.id, t2.id), ("0001", "0002"))
        self.assertTrue(t1.path.name.startswith("0001-proj-1234-total-rounding"))
        again = tasks.parse(t1.path)
        self.assertEqual(again.title, "PROJ-1234: Total rounding")
        self.assertEqual(again.body, body)
        self.assertEqual(again.num("budget_usd"), 5.0)
        again.set(status="running", cost_usd=1.23456)
        again.save()
        self.assertEqual(tasks.parse(t1.path).get("cost_usd"), "1.2346")

    def test_find(self):
        t = tasks.create("Something", "x", jira="PROJ-9", status="ready")
        for ref in ("1", "0001", t.path.stem, "proj-9", str(t.path)):
            self.assertEqual(tasks.find(ref).id, "0001", ref)
        with self.assertRaises(LookupError):
            tasks.find("99")

    def test_slugify(self):
        self.assertEqual(tasks.slugify("Corrección de Año: ¿ñandú?"), "correccion-de-ano-nandu")


if __name__ == "__main__":
    unittest.main()


class TestRunNote(unittest.TestCase):
    """`sadyanx run <id> --note`: your note goes into the description, before the fenced ticket."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SADYANX_ROOT"] = self.tmp.name
        os.environ["SADYANX_STATE"] = str(Path(self.tmp.name) / "state")

    def tearDown(self):
        os.environ.pop("SADYANX_ROOT", None)
        os.environ.pop("SADYANX_STATE", None)
        self.tmp.cleanup()

    def test_note_is_saved_before_the_ticket_and_counts_as_news(self):
        from sadyanxlib import cli, runner
        body = "## Context\n\nx\n\n## Ticket (verbatim)\n\nthe ticket\n"
        t = tasks.create("PROJ-1: x", body, type="code", repo="x", status="blocked")
        with mock.patch("builtins.print"):
            cli.add_note(t, "Renew the exception to 2027-01-01.")
        again = tasks.find(t.id)
        self.assertEqual(again.get("body_seen"), runner.body_digest(body))  # baseline for an older task
        self.assertLess(again.body.index("## Note from your user"), again.body.index("## Ticket (verbatim)"))
        self.assertTrue(again.body.rstrip().endswith("the ticket"))
        self.assertNotEqual(runner.body_digest(again.body), again.get("body_seen"))

    def test_no_note_on_a_running_task(self):
        from sadyanxlib import cli
        t = tasks.create("PROJ-2: y", "## Context\n\ny\n", type="code", repo="x", status="running")
        with self.assertRaises(SystemExit):
            cli.add_note(t, "do something else")
        self.assertNotIn("Note from your user", tasks.find(t.id).body)
