import io
import json
import os
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sadyanxlib import mcp_server, paths  # noqa: E402


class FakeRun:
    """Stands in for subprocess.run: records the argument list, answers like the CLI."""

    def __init__(self, code=0, stdout='{"ok": true}', stderr=""):
        self.calls, self.code, self.stdout, self.stderr = [], code, stdout, stderr

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        return subprocess.CompletedProcess(args, self.code, self.stdout, self.stderr)


def call(name, arguments, env=None, run=None):
    msg = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    res = mcp_server.handle(msg, env or {}, run or FakeRun())["result"]
    return res["isError"], res["content"][0]["text"]


class TestMcpServer(unittest.TestCase):
    def test_handshake_and_tools(self):
        init = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "2025-03-26"}}, {})
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, {}))
        tools = {t["name"]: t for t in mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {})
                 ["result"]["tools"]}
        self.assertEqual(set(tools), {"status", "task", "report", "timeline", "run", "approve", "reject"})
        self.assertTrue(tools["task"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["run"]["annotations"]["readOnlyHint"])  # a write: the app may ask first
        self.assertEqual(set(tools["run"]["inputSchema"]["properties"]), {"task"})  # no mode, no flags
        self.assertTrue(tools["timeline"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["report"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["status"]["annotations"]["readOnlyHint"])
        self.assertFalse(tools["approve"]["annotations"]["readOnlyHint"])  # the app asks before running it
        err = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}, {})
        self.assertEqual(err["error"]["code"], -32601)

    def test_status_runs_the_cli_without_a_shell(self):
        run = FakeRun()
        self.assertEqual(call("status", {"days": 7}, run=run), (False, '{"ok": true}'))
        args, kw = run.calls[0]
        self.assertEqual(args[-4:], ["status", "--json", "--days", "7"])
        self.assertNotIn("shell", kw)
        for bad in (0, 400, "7", True, 2.5):
            with self.subTest(days=bad):
                self.assertTrue(call("status", {"days": bad})[0])

    def test_timeline_runs_the_log_command(self):
        run = FakeRun(stdout='{"task": "0005", "events": []}')
        self.assertEqual(call("timeline", {"task": "0005"}, run=run), (False, '{"task": "0005", "events": []}'))
        self.assertEqual(run.calls[0][0][-3:], ["log", "0005", "--json"])
        for bad in ({"task": "0005; id"}, {"task": "../0005"}, {}, {"task": "0005", "n": 9}):
            with self.subTest(args=bad):
                run = FakeRun()
                self.assertTrue(call("timeline", bad, run=run)[0])
                self.assertEqual(run.calls, [])
        self.assertTrue(call("timeline", {"task": "0005"}, run=FakeRun(stdout="no events"))[0])
        err, text = call("timeline", {"task": "0005"}, env={"SADYANX_TASK_ID": "0005"})
        self.assertTrue(err)
        self.assertIn("not available inside a sadyanx agent session", text)

    def test_task_runs_show_json(self):
        run = FakeRun(stdout='{"id": "0005", "meta": {}, "body": "## Acceptance criteria"}')
        self.assertFalse(call("task", {"task": "0005"}, run=run)[0])
        self.assertEqual(run.calls[0][0][-3:], ["show", "0005", "--json"])
        self.assertTrue(call("task", {"task": "0005"}, run=FakeRun(stdout="id: 0005"))[0])

    def test_status_must_be_json(self):
        err, text = call("status", {}, run=FakeRun(stdout="Sady: hi"))
        self.assertTrue(err)
        self.assertIn("did not print JSON", text)

    def test_approve_and_reject_name_one_approval(self):
        run = FakeRun(stdout="approved: [3f9a1c2e] deploy\ntask 0005 running in the background\n")
        err, text = call("approve", {"task": "0005", "approval": "3f9a1c2e"}, run=run)
        self.assertFalse(err)
        self.assertIn("running in the background", text)
        self.assertEqual(run.calls[0][0][-3:], ["approve", "0005", "3f9a1c2e"])
        run = FakeRun(stdout="rejected")
        reason = "not on Friday's deploy; $(rm -rf ~) `id`"
        self.assertFalse(call("reject", {"task": "0005", "approval": "3f9a1c2e", "reason": reason}, run=run)[0])
        self.assertEqual(run.calls[0][0][-5:], ["reject", "0005", "3f9a1c2e", "--reason", reason])  # one argument

    def test_bad_arguments_never_reach_the_cli(self):
        run = FakeRun()
        bad = [
            ("approve", {"task": "0005; rm -rf /", "approval": "3f9a1c2e"}),
            ("approve", {"task": "0005", "approval": "3F9A1C2E"}),
            ("approve", {"task": "0005", "approval": "3f9a1c2e0"}),
            ("approve", {"task": "0005"}),
            ("approve", {"task": "0005", "approval": "3f9a1c2e", "all": True}),       # never --all
            ("approve", {"task": "0005", "approval": "3f9a1c2e", "reason": "x"}),     # approve takes no reason
            ("reject", {"task": "0005", "approval": "3f9a1c2e", "reason": "x" * 301}),
            ("reject", {"task": "0005", "approval": "3f9a1c2e", "reason": ["x"]}),
            ("run", {"task": "0005; open -a Calculator"}),
            ("run", {"task": "0005", "mode": "deep"}),       # no overrides: the task's own mode
            ("run", {"task": "0005", "auto": True}),
            ("run", {}),
            ("task", {"task": "../0005"}),
            ("task", {"task": "0005", "json": False}),
            ("kill", {}),
        ]
        for name, args in bad:
            with self.subTest(name=name, args=args):
                self.assertTrue(call(name, args, run=run)[0])
        self.assertEqual(run.calls, [])

    def test_cli_failures_are_tool_errors(self):
        run = FakeRun(code=1, stderr="sadyanx: the kill switch is on: nothing is approved or rejected\n")
        err, text = call("approve", {"task": "0005", "approval": "3f9a1c2e"}, run=run)
        self.assertTrue(err)
        self.assertTrue(text.startswith("the kill switch is on"))

    def test_refuses_everything_inside_an_agent_session(self):
        run = FakeRun()
        for env in ({"SADYANX_GUARD_CTX": "/x/guard.json"}, {"SADYANX_TASK_ID": "0005"}):
            for name, args in (("status", {}), ("approve", {"task": "0005", "approval": "3f9a1c2e"}),
                               ("run", {"task": "0005"}), ("task", {"task": "0005"})):
                with self.subTest(env=env, name=name):
                    err, text = call(name, args, env=env, run=run)
                    self.assertTrue(err)
                    self.assertIn("agent session", text)
        self.assertEqual(run.calls, [])

    def test_serve_speaks_one_json_per_line(self):
        lines = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            "not json",
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            "",
        ]) + "\n"
        out = io.StringIO()
        mcp_server.serve({}, io.StringIO(lines), out)
        replies = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(replies[0], {"jsonrpc": "2.0", "id": 1, "result": {}})
        self.assertEqual(replies[1]["error"]["code"], -32700)
        self.assertEqual(len(replies), 2)



class Script:
    """subprocess.run answering each call in turn (the CLI, then `open`)."""

    def __init__(self, *answers):
        self.calls, self.answers = [], list(answers)

    def __call__(self, args, **kw):
        self.calls.append((args, kw))
        code, out, err = self.answers.pop(0)
        return subprocess.CompletedProcess(args, code, out, err)


class TestRunTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["TMPDIR"] = self.tmp.name
        tempfile.tempdir = None  # so mkdtemp honors TMPDIR

    def tearDown(self):
        os.environ.pop("TMPDIR", None)
        tempfile.tempdir = None
        self.tmp.cleanup()

    def test_autonomous_starts_in_the_background_and_opens_nothing(self):
        run = Script((0, "task 0005 running in the background (pid 42).\n", ""))
        err, text = call("run", {"task": "0005"}, run=run)
        self.assertFalse(err)
        self.assertIn("in the background", text)
        args, kw = run.calls[0]
        self.assertEqual(args[-3:], ["run", "0005", "--move-jira"])  # the harness moves Jira, as /task run does
        self.assertNotIn("shell", kw)
        self.assertEqual(len(run.calls), 1)

    def test_supervised_opens_a_terminal_on_exactly_that_task(self):
        run = Script((3, "task 0005 runs supervised...\n  run it in a terminal: x; rm -rf ~\n", ""), (0, "", ""))
        err, text = call("run", {"task": "0005"}, run=run)
        self.assertFalse(err, text)
        self.assertIn("Terminal window", text)
        args = run.calls[1][0]
        self.assertEqual(args[:3], [mcp_server.OPEN, "-a", "Terminal"])
        script = Path(args[3])
        self.assertTrue(script.name.endswith(".command"))
        self.assertEqual(script.stat().st_mode & 0o777, 0o700)
        body = script.read_text()
        # the command comes from the server, never from the CLI's printed text
        self.assertNotIn("rm -rf ~", body)
        self.assertTrue(body.rstrip().endswith(f"{paths.sadyanx_bin()} run 0005 --watch --move-jira"))
        self.assertIn(f"cd {paths.root()}", body)

    def test_refusals_open_nothing(self):
        for code, err_text in ((1, "sadyanx: the kill switch is on (sadyanx unkill to clear it)\n"),
                               (1, "sadyanx: the task is already running\n"),
                               (2, "usage: sadyanx run ...\n")):
            with self.subTest(err=err_text):
                run = Script((code, "", err_text))
                err, text = call("run", {"task": "0005"}, run=run)
                self.assertTrue(err)
                self.assertNotIn("sadyanx: ", text[:9])
                self.assertEqual(len(run.calls), 1)

    def test_terminal_that_does_not_open_is_an_error(self):
        run = Script((3, "", ""), (1, "", "Unable to find application named 'Terminal'"))
        err, text = call("run", {"task": "0005"}, run=run)
        self.assertTrue(err)
        self.assertIn("sadyanx run 0005", text)


class TestReportTool(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["SADYANX_ROOT"] = self.tmp.name
        (paths.run_dir("0005")).mkdir(parents=True)
        (paths.run_dir("0005") / "report.md").write_text("# 0005 — Deploy\n\n- **Status:** done\n")

    def tearDown(self):
        os.environ.pop("SADYANX_ROOT", None)
        self.tmp.cleanup()

    def test_reads_the_report_without_the_cli(self):
        run = FakeRun()
        self.assertEqual(call("report", {"task": "0005"}, run=run), (False, "# 0005 — Deploy\n\n- **Status:** done\n"))
        self.assertEqual(run.calls, [])

    def test_missing_or_bad(self):
        self.assertEqual(call("report", {"task": "0006"}), (True, "task 0006 has no report yet"))
        for args in ({"task": "../config"}, {"task": "0005/../../x"}, {}, {"task": "0005", "path": "/etc/passwd"}):
            with self.subTest(args=args):
                self.assertTrue(call("report", args)[0])

    def test_no_link_out_of_runs(self):
        secret = Path(self.tmp.name) / "config" / "sadyanx.toml"
        secret.parent.mkdir()
        secret.write_text("token = 'x'")
        (paths.run_dir("0007")).mkdir()
        (paths.run_dir("0007") / "report.md").symlink_to(secret)
        err, text = call("report", {"task": "0007"})
        self.assertTrue(err)
        self.assertNotIn("token", text)

    def test_big_reports_are_cut(self):
        (paths.run_dir("0005") / "report.md").write_text("x" * (mcp_server.MAX_REPORT + 10))
        err, text = call("report", {"task": "0005"})
        self.assertFalse(err)
        self.assertIn("cut at 256 KB", text)
        self.assertLess(len(text), mcp_server.MAX_REPORT + 300)

    def test_refused_inside_an_agent_session(self):
        self.assertTrue(call("report", {"task": "0005"}, env={"SADYANX_TASK_ID": "0005"})[0])


if __name__ == "__main__":
    unittest.main()
