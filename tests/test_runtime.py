# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline checks for configuration, node selection and room diagnostics."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import health
import hmcl_nodes
import start


class ConfigurationTests(unittest.TestCase):
    def test_random_by_default(self):
        self.assertEqual(start.settings({}), {"port": 25565, "public_servers": []})

    def test_private_config_round_trip(self):
        endpoint = "tcp://example.invalid:11010"
        code = "U/" + "-".join(["TEST"] * 4)
        cfg = start.settings({"MC_PORT": "25575", "ROOM_CODE": code.lower(),
                              "PUBLIC_SERVERS": f" {endpoint}, ,{endpoint}"})
        self.assertEqual(cfg, {"port": 25575, "code": code, "public_servers": [endpoint]})
        with tempfile.TemporaryDirectory() as directory:
            path = start.write_config(cfg, directory)
            self.assertEqual(tomllib.loads(path.read_text(encoding="utf-8")), cfg)
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_reject_invalid_settings_without_echoing_values(self):
        for key, value in (("MC_PORT", "0"), ("MC_PORT", "65536"), ("MC_PORT", "not-a-port"),
                           ("ROOM_CODE", "private-input"), ("PUBLIC_SERVERS", "bad-address"),
                           ("PUBLIC_SERVERS", "tcp://example.invalid:99999")):
            with self.subTest(key=key), self.assertRaises(SystemExit) as failure:
                start.settings({key: value})
            self.assertNotIn(f"'{value}'", str(failure.exception))
            if len(value) > 5:
                self.assertNotIn(value, str(failure.exception))

    def test_guest_and_fixed_code_logs_do_not_repeat_private_details(self):
        stream = io.StringIO("玩家加入: private-name\n使用固定联机码: private-code\n")
        with redirect_stdout(io.StringIO()) as output:
            start.output(stream, [])
        self.assertEqual(output.getvalue().strip(), "[房间] 有访客加入")

    def test_nodes_require_a_known_origin_and_matching_region(self):
        prefix = "https://terracotta.glavo.site/"
        nodes = [prefix + str(UUID(int=i)) for i in range(12)]
        items = [{"url": nodes[0], "region": "cn"}, {"url": nodes[0]},
                 {"url": nodes[1], "region": "DE"}, {"url": nodes[2]},
                 {"url": nodes[3] + "?q=invalid"}, {"url": nodes[4].replace("https:", "http:")},
                 {"url": nodes[5].replace(".site/", ".site.example.invalid/")}, None]
        self.assertEqual(hmcl_nodes.filter_nodes(items, "CN"), [nodes[0], nodes[2]])
        self.assertEqual(hmcl_nodes.filter_nodes([{"url": n} for n in nodes], "CN"), nodes[:8])


class HealthTests(unittest.TestCase):
    def sample(self, **overrides):
        values = dict(mc="OK", room="OK", guests=0, rpc=["OK"] * 3, local=True,
                      connected=1, total=2, remote=0)
        return {**values, **overrides}

    def test_guest_during_rpc_timeout_is_counted_after_queries(self):
        completed = []

        def timeout(cli, port, op):
            completed.append(op)
            return "timeout", None

        def profiles(room, minecraft):
            self.assertCountEqual(completed, health.OPS)
            self.assertEqual((room, minecraft), (13448, 25565))
            return "OK", 1

        with (patch.object(health, "locate", return_value=("cli", 12345, 13448)),
              patch.object(health, "tcp_status", return_value="OK"),
              patch.object(health, "query", side_effect=timeout),
              patch.object(health, "room_status", side_effect=profiles)):
            result = health.inspect_server(1, 25565)
        self.assertTrue(health.ready(result))
        self.assertFalse(health.may_recover(result))
        self.assertIn("已有陶瓦访客", health.summary(result))
        self.assertIn("RPC=timeout", health.summary(result))

    def test_expired_process_is_not_counted_as_online(self):
        with (patch.object(health, "locate", side_effect=[("cli", 12345, 13448), None]),
              patch.object(health, "tcp_status", return_value="OK"),
              patch.object(health, "query", return_value=("timeout", None)),
              patch.object(health, "room_status") as profiles):
            result = health.inspect_server(1, 25565)
        profiles.assert_not_called()
        self.assertFalse(health.ready(result))
        self.assertFalse(health.may_recover(result))

    def test_automatic_recovery_requires_an_empty_room_and_all_timeouts(self):
        sample = self.sample(rpc=["timeout"] * 3)
        self.assertTrue(health.may_recover(sample))
        for change in (dict(guests=None), dict(guests=1), dict(room="failed"),
                       dict(rpc=["timeout", "OK", "timeout"])):
            self.assertFalse(health.may_recover({**sample, **change}))

    def test_guest_does_not_mask_a_down_game_or_room(self):
        self.assertTrue(health.ready(self.sample()))
        self.assertTrue(health.ready(self.sample(connected=0, remote=1)))
        for change in (dict(connected=0), dict(guests=2, mc="failed"),
                       dict(guests=1, room="failed"), dict(guests=1, rpc=["missing"] * 3)):
            self.assertFalse(health.ready(self.sample(**change)))

    def test_rpc_errors_do_not_require_json_output(self):
        for result, expected in (
            (subprocess.CompletedProcess([], 1, b"", b"deadline has elapsed"), "timeout"),
            (subprocess.CompletedProcess([], 0, b"{}", b""), "invalid"),
            (subprocess.CompletedProcess([], 0, b"[]", b""), "OK"),
            (subprocess.CompletedProcess([], 0, b"", b""), "error"),
        ):
            with patch.object(health.subprocess, "run", return_value=result):
                self.assertEqual(health.query("cli", 12345, "peer")[0], expected)

    def test_handshake_checks_ping_game_port_and_profiles(self):
        profiles = json.dumps([{"kind": "HOST"}, {"kind": "GUEST"}]).encode()
        for port, expected in ((25565, ("OK", 1)), (25566, ("port-mismatch", None))):
            responses = (health.FINGERPRINT, struct.pack(">H", port), profiles)
            wire = io.BytesIO(b"".join(struct.pack(">BI", 0, len(x)) + x for x in responses))
            with patch.object(health.socket, "create_connection") as connect:
                sock = connect.return_value.__enter__.return_value
                sock.recv.side_effect = lambda size: wire.read(min(size, 3))
                self.assertEqual(health.room_status(13448, 25565), expected)

    def test_invalid_or_oversized_room_responses(self):
        for header, error in ((b"", EOFError), (struct.pack(">BI", 1, 0), ValueError),
                              (struct.pack(">BI", 0, 262145), ValueError)):
            sock = Mock()
            sock.recv.return_value = header
            with self.assertRaises(error):
                health.request(sock, b"c:ping")

    def test_health_record_is_temporary_and_has_no_endpoints(self):
        with (tempfile.TemporaryDirectory() as folder,
              patch.object(health, "STATUS", Path(folder) / "status.json"),
              patch.object(health.time, "monotonic", return_value=100) as clock,
              redirect_stdout(io.StringIO())):
            self.assertEqual(health.check(), 1)
            health.publish(self.sample(extra="tcp://example.invalid:11010"))
            self.assertNotIn("example.invalid", health.STATUS.read_text(encoding="utf-8"))
            self.assertEqual(health.check(), 0)
            clock.return_value = 155
            self.assertEqual(health.check(), 1)


if __name__ == "__main__":
    unittest.main()
