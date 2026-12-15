"""Exercise only synthetic local fixtures. No checkout data reaches a harness."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bisim import harness
from bisim.source import ConfigurationError

AVAILABLE = [{"rule": "available", "type": "integer", "value": 1}]


class FixtureTests(unittest.TestCase):
    def test_fresh_files_on_each_side_and_cleanup(self):
        with TemporaryDirectory() as folder, patch.object(harness.tempfile, "tempdir", folder):
            for side in ("source", "source", "target"):
                pin = harness.fingerprint("file", side)
                self.assertEqual(harness.run("file", side, expected=pin), AVAILABLE)
                self.assertEqual(list(Path(folder).iterdir()), [])

    def test_cannot_supply_paths_destinations_or_mutate_a_read_plan(self):
        pin = harness.fingerprint("http", "source")
        with patch.object(harness, "_Tenant") as tenant:
            for channel, side in (
                ("file", "../external"),
                ("http", "https://example.invalid/"),
                ("image:latest", "target"),
                ("http", "target"),
            ):
                with self.assertRaises(ValueError):
                    harness.run(channel, side, expected=pin)
            for channel, expected, write in (
                ("file", pin, True),
                ("http", None, True),
                ("http", pin, True),
                ("http", pin, 1),
            ):
                with self.assertRaises(ValueError):
                    harness.run(channel, "source", expected=expected, allow_write=write)
            tenant.assert_not_called()

    def test_read_and_one_explicit_return_each_expose_only_response(self):
        for side in ("source", "target"):
            for write in (False, True):
                pin = harness.fingerprint("http", side, allow_write=write)
                with patch.object(harness, "_request", wraps=harness._request) as request:
                    result = harness.run("http", side, expected=pin, allow_write=write)
                self.assertEqual(result, AVAILABLE)
                paths = [call.args[2] for call in request.call_args_list]
                operation = "/return" if write else "/availability"
                self.assertEqual(paths, ["/release", operation, "/release"])
                self.assertEqual(request.call_args.args[0].socket.fileno(), -1)

    def test_wrong_missing_reused_or_cross_tenant_receipts_cannot_write(self):
        with (
            harness._Tenant("source", "pin", True) as writer,
            harness._Tenant("source", "pin", True) as other,
            harness._Tenant("source", "pin", False) as diagnostic,
        ):
            receipt = writer.receipt
            for tenant, release, token in (
                (writer, "stale", receipt),
                (writer, "pin", None),
                (writer, "pin", "invalid"),
                (other, "pin", receipt),
                (diagnostic, "pin", receipt),
            ):
                with self.assertRaises(ValueError):
                    harness._request(tenant, release, "/return", token)
            self.assertEqual((writer.active, other.active, diagnostic.active), (1, 1, 0))
            self.assertEqual(harness._request(writer, "pin", "/return", receipt), (b"1", None))
            with self.assertRaises(ValueError):
                harness._request(writer, "pin", "/return", receipt)
            self.assertEqual(writer.active, 0)

    def test_redirect_is_never_followed(self):
        def redirect(handler):
            handler.send_response_only(307)
            handler.send_header("Location", "https://example.invalid/")
            handler.end_headers()

        with (
            patch.object(harness._Handler, "do_GET", redirect),
            patch.object(harness, "HTTPConnection", wraps=harness.HTTPConnection) as connection,
        ):
            with self.assertRaises(ValueError):
                harness.run("http", "target")
            self.assertEqual(connection.call_count, 1)
            self.assertEqual(connection.call_args.args[0], "127.0.0.1")

    def test_release_drift_after_replay_discards_the_observation(self):
        request = harness._request

        def change(server, pin, path, receipt=None):
            result = request(server, pin, path, receipt)
            if path == "/availability":
                server.release = "changed"
            return result

        with patch.object(harness, "_request", side_effect=change), self.assertRaises(ValueError):
            harness.run("http", "target")

    def test_pinned_image_and_cleanup_even_on_failed_execution(self):
        with patch.object(harness, "Sandbox") as factory:
            sandbox = factory.return_value
            sandbox.image = "sha256:" + "0" * 64
            pin = harness.fingerprint("image", "source")
            sandbox.image = "sha256:" + "1" * 64
            with self.assertRaises(ValueError):
                harness.run("image", "source", expected=pin)
            sandbox._run.assert_not_called()
            sandbox._run.side_effect = ConfigurationError("private runtime detail")
            with self.assertRaisesRegex(ValueError, "^The isolated fixture could not complete.$"):
                harness.run("image", "source")
            args = sandbox._run.call_args.args
            for flag in ("--read-only", "--network=none", "--cap-drop=ALL", "--pull=never"):
                self.assertIn(flag, args)
            self.assertNotIn("--mount", args)
            self.assertIn(sandbox.image, args)
            sandbox._remove.assert_called_once_with("container", args[args.index("--name") + 1])

    @unittest.skipUnless(os.environ.get("BISIM_E2E") == "1", "requires local pilot image")
    def test_real_image_and_chromium(self):
        for channel in ("image", "browser"):
            for side in ("source", "source", "target"):
                with self.subTest(channel=channel, side=side):
                    pin = harness.fingerprint(channel, side)
                    self.assertEqual(harness.run(channel, side, expected=pin), AVAILABLE)

    @unittest.skipUnless(os.environ.get("BISIM_E2E") == "1", "requires local pilot image")
    def test_chromium_refuses_redirect_and_unexpected_subrequest(self):
        script = harness._SCRIPT.read_bytes()
        # Fixed mutations inside the isolated test container. Relax CSP on the second
        # page to exercise the browser route guard independently.
        redirect = script.replace(
            b"response.writeHead(200, {",
            b'response.writeHead(307, { Location: "/availability",',
        )
        extra = script.replace(b"default-src 'none'", b"default-src 'self'").replace(
            b"<output ", b'<img src="/availability"><output '
        )
        for modified in (redirect, extra):
            self.assertNotEqual(modified, script)
            with (
                patch.object(harness, "_SCRIPT") as fixture,
                self.assertRaisesRegex(ValueError, "could not complete"),
            ):
                fixture.read_bytes.return_value = modified
                harness.run("browser", "target")
