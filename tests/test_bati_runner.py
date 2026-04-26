from __future__ import annotations

import unittest

import pexpect

from apps.api.bati_api.services.bati_runner import (
    BSnifferSession,
    _BSNIFFER_SESSIONS,
    send_bsniffer_action,
)


class FakePassGeneProcess:
    """Minimal pexpect-like process for the pass-gene EOF edge case."""

    def __init__(self) -> None:
        self.before = ""
        self.after = ""
        self.timeout = None
        self.sent: list[str] = []
        self.expect_calls = 0

    def sendline(self, value: str) -> None:
        self.sent.append(value)

    def expect(self, *_args, **_kwargs) -> int:
        self.expect_calls += 1
        if self.expect_calls == 1:
            self.before = "\r\n"
            self.after = "Next sequence? [y/n]"
            return 0

        self.before = "\r\n"
        self.after = ""
        raise pexpect.EOF("BSniffer closed after final skipped gene")

    def isalive(self) -> bool:
        return False


class BatiRunnerTests(unittest.TestCase):
    def tearDown(self) -> None:
        _BSNIFFER_SESSIONS.clear()

    def test_pass_gene_treats_eof_after_confirmation_as_success(self) -> None:
        process = FakePassGeneProcess()
        session = BSnifferSession(
            session_id="session1",
            project_name="demo",
            gt_filename="demo.gt",
            process=process,  # type: ignore[arg-type]
        )
        _BSNIFFER_SESSIONS[session.session_id] = session

        transcript = send_bsniffer_action(session.session_id, "pass_gene")

        self.assertEqual(process.sent, ["8", "y"])
        self.assertIn("Next sequence? [y/n]", transcript)


if __name__ == "__main__":
    unittest.main()
