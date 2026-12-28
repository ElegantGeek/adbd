#!/usr/bin/env python3
"""Tests for the adbd CLI (stdlib unittest, no external dependencies)."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI_PATH = REPO_ROOT / "cli" / "adbd"

_loader = SourceFileLoader("adbd_cli", str(CLI_PATH))
_spec = importlib.util.spec_from_loader("adbd_cli", _loader)
adbd_mod = importlib.util.module_from_spec(_spec)
_loader.exec_module(adbd_mod)


FAKE_ADB_BODY = r'''
import json, os, sys
from pathlib import Path

state_dir = Path(os.environ["FAKE_ADB_STATE"])
state_dir.mkdir(parents=True, exist_ok=True)
state_file = state_dir / "state.json"
try:
    state = json.loads(state_file.read_text(encoding="utf-8"))
except Exception:
    state = {}
state.setdefault("devices", [])
state.setdefault("pair_ok", [])
state.setdefault("connect_ok", [])
args = sys.argv[1:]

with open(state_dir / "calls.log", "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args, ensure_ascii=False) + "\n")

def save():
    state_file.write_text(json.dumps(state), encoding="utf-8")

def ensure_keys():
    home = Path(os.environ.get("HOME", str(Path.home())))
    adir = home / ".android"
    adir.mkdir(parents=True, exist_ok=True)
    key = adir / "adbkey"
    pub = adir / "adbkey.pub"
    if not key.exists():
        key.write_text("FAKE-PRIVATE-KEY\n", encoding="utf-8")
        os.chmod(key, 0o600)
    if not pub.exists():
        pub.write_text("FAKE-PUBLIC-KEY\n", encoding="utf-8")
        os.chmod(pub, 0o600)

if not args:
    sys.exit(1)
command = args[0]
if command == "devices":
    print("List of devices attached")
    for entry in state["devices"]:
        if isinstance(entry, list):
            print(entry[0] + "\t" + entry[1])
        else:
            print(entry + "\tdevice")
    print()
    sys.exit(0)
if command == "pair":
    addr = args[1] if len(args) > 1 else ""
    code = args[2] if len(args) > 2 else ""
    if (addr + " " + code) in state["pair_ok"]:
        ensure_keys()
        print("Successfully paired to " + addr + " [guid=adb-fake]")
        save()
        sys.exit(0)
    print("Failed: Unable to start pairing client.")
    sys.exit(1)
if command == "connect":
    addr = args[1] if len(args) > 1 else ""
    if addr in state["connect_ok"] or "any" in state["connect_ok"]:
        ensure_keys()
        if addr not in state["devices"]:
            state["devices"].append(addr)
        save()
        print("connected to " + addr)
        sys.exit(0)
    print("failed to connect to " + addr)
    sys.exit(1)
if command == "keygen":
    ensure_keys()
    sys.exit(0)
print("unsupported command: " + command)
sys.exit(1)
'''


class AdbdTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.state_dir = self.tmp / "state"
        self.state_dir.mkdir()
        self.fakebin = self.tmp / "bin"
        self.fakebin.mkdir()
        self.emptybin = self.tmp / "emptybin"
        self.emptybin.mkdir()
        self.fake_adb = self.fakebin / "adb"
        self._write_fake_adb(self.fake_adb)
        self.write_state()
        self.base_env = {
            "HOME": str(self.home),
            "PATH": ":".join(
                [str(self.fakebin), str(Path(sys.executable).parent), "/usr/bin", "/bin"]
            ),
            "FAKE_ADB_STATE": str(self.state_dir),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }

    def _write_fake_adb(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!" + sys.executable + "\n" + FAKE_ADB_BODY, encoding="utf-8")
        os.chmod(path, 0o755)

    def write_state(self, **kwargs):
        state = {"devices": [], "pair_ok": [], "connect_ok": []}
        state.update(kwargs)
        (self.state_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")

    def read_calls(self):
        log = self.state_dir / "calls.log"
        if not log.exists():
            return []
        return [
            json.loads(line)
            for line in log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def run_cli(self, *args, env=None, use_executable=False):
        cmd = [str(CLI_PATH)] if use_executable else [sys.executable, str(CLI_PATH)]
        run_env = (self.base_env if env is None else env).copy()
        return subprocess.run(
            [*cmd, *args],
            env=run_env,
            cwd=str(self.tmp),
            capture_output=True,
            text=True,
            timeout=30,
        )

    @staticmethod
    def parse_kv(stdout):
        line = stdout.strip().splitlines()[-1]
        return dict(part.split("=", 1) for part in line.split())

    def start_listener(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(8)
        self.addCleanup(server.close)
        return server, server.getsockname()[1]

    @staticmethod
    def unused_port():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    def write_archive(self, host, port, serial, adbkey="ARCHIVE-KEY\n", adbpub="ARCHIVE-PUB\n"):
        d = self.home / ".adbd"
        keys = d / "keys"
        keys.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        (keys / "adbkey").write_text(adbkey, encoding="utf-8")
        (keys / "adbkey.pub").write_text(adbpub, encoding="utf-8")
        conn = {
            "host": host,
            "port": port,
            "serial": serial,
            "updated_at": "2026-12-27T12:00:00+08:00",
        }
        (d / "connection.json").write_text(json.dumps(conn), encoding="utf-8")
        return d, conn

    def assert_key_perms(self, path):
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, f"{path} should be 600")

    def assert_dir_700(self, path):
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700, f"{path} should be 700")


class ParsePairTextTests(AdbdTestCase):
    def test_numbered_multiple_groups(self):
        text = (
            "altdb 接入提示词：\n"
            "1. 配对：adb pair 192.168.1.10:37001 012345\n"
            "   连接：adb connect 192.168.1.10:37002\n"
            "2. 配对：adb pair 192.168.1.11:37003 654321\n"
            "   连接：adb connect 192.168.1.11:37004\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 2)
        self.assertEqual(
            groups[0],
            {
                "host": "192.168.1.10",
                "pair_port": 37001,
                "code": "012345",
                "connect_host": "192.168.1.10",
                "connect_port": 37002,
            },
        )
        self.assertEqual(groups[0]["code"], "012345")  # leading zero kept
        self.assertEqual(groups[1]["host"], "192.168.1.11")
        self.assertEqual(groups[1]["pair_port"], 37003)
        self.assertEqual(groups[1]["code"], "654321")
        self.assertEqual(groups[1]["connect_port"], 37004)

    def test_only_pair_lines_are_valid(self):
        text = (
            "配对：adb pair 10.0.0.5:40000 000123\n"
            "配对：adb pair 10.0.0.6:40002 999999\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 2)
        self.assertIsNone(groups[0]["connect_port"])
        self.assertIsNone(groups[0]["connect_host"])
        self.assertEqual(groups[0]["code"], "000123")
        self.assertEqual(groups[1]["host"], "10.0.0.6")
        self.assertIsNone(groups[1]["connect_port"])

    def test_out_of_order_and_interleaved(self):
        # Connect line before pair line, no numbering.
        text = (
            "连接：adb connect 10.0.0.7:41000\n"
            "配对：adb pair 10.0.0.7:40999 111222\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["pair_port"], 40999)
        self.assertEqual(groups[0]["code"], "111222")
        self.assertEqual(groups[0]["connect_port"], 41000)

        # Numbered groups interleaved: all pair lines first, connect lines later.
        text = (
            "1. 配对：adb pair 10.0.0.1:30001 111111\n"
            "2. 配对：adb pair 10.0.0.2:30002 222222\n"
            "1. 连接：adb connect 10.0.0.1:40001\n"
            "2. 连接：adb connect 10.0.0.2:40002\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 2)
        self.assertEqual((groups[0]["host"], groups[0]["connect_port"]), ("10.0.0.1", 40001))
        self.assertEqual((groups[1]["host"], groups[1]["connect_port"]), ("10.0.0.2", 40002))

        # Connect line listed before its numbered pair line.
        text = (
            "连接2：adb connect 10.0.0.2:40002\n"
            "配对1：adb pair 10.0.0.1:30001 111111\n"
            "配对2：adb pair 10.0.0.2:30002 222222\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["host"], "10.0.0.1")
        self.assertIsNone(groups[0]["connect_port"])
        self.assertEqual(groups[1]["connect_port"], 40002)

    def test_missing_items_and_leading_zero(self):
        text = (
            "配对1：adb pair 10.0.0.1:30001 000123\n"
            "配对2：adb pair 10.0.0.2:30002 12345\n"
            "连接3：adb connect 10.0.0.3:40003\n"
            "连接：adb connect 10.0.0.1:40001\n"
        )
        groups = adbd_mod.parse_pair_text(text)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["host"], "10.0.0.1")
        self.assertEqual(groups[0]["code"], "000123")
        self.assertEqual(groups[0]["connect_port"], 40001)

        # Missing code, invalid port and orphan connect yield no groups.
        self.assertEqual(adbd_mod.parse_pair_text("配对：adb pair 10.0.0.9:30003"), [])
        self.assertEqual(
            adbd_mod.parse_pair_text("配对：adb pair 10.0.0.9:99999 123456"), []
        )
        self.assertEqual(adbd_mod.parse_pair_text("连接：adb connect 10.0.0.9:40004"), [])
        self.assertEqual(adbd_mod.parse_pair_text("这里没有任何配对信息"), [])

    def test_split_host_port(self):
        self.assertEqual(adbd_mod.split_host_port("192.168.1.2:5555"), ("192.168.1.2", 5555))
        self.assertEqual(adbd_mod.split_host_port("[fe80::1]:5555"), ("fe80::1", 5555))
        self.assertIsNone(adbd_mod.split_host_port("192.168.1.2"))
        self.assertIsNone(adbd_mod.split_host_port("host:0"))
        self.assertIsNone(adbd_mod.split_host_port("host:70000"))


class StatusAndConnectTests(AdbdTestCase):
    def test_status_disconnected_connected_and_json(self):
        proc = self.run_cli("status")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "status=disconnected")

        self.write_state(devices=[["192.168.1.5:5555", "unauthorized"]])
        proc = self.run_cli("status")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stdout.strip(), "status=disconnected")

        self.write_state(devices=["192.168.1.5:5555"])
        proc = self.run_cli("status")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "status=connected serial=192.168.1.5:5555")

        proc = self.run_cli("status", "--json")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(
            json.loads(proc.stdout), {"status": "connected", "serial": "192.168.1.5:5555"}
        )

        proc = self.run_cli("--json", "status")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout)["serial"], "192.168.1.5:5555")

    def test_connect_without_archive_exit1(self):
        self.write_state(connect_ok=["any"])
        proc = self.run_cli("connect")
        self.assertEqual(proc.returncode, 1)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "no_connection")
        self.assertEqual(self.read_calls(), [])

    def test_connect_success_restores_missing_keys(self):
        host, port = "10.0.0.8", 39001
        target = f"{host}:{port}"
        self.write_archive(host, port, target)
        self.write_state(connect_ok=[target])

        proc = self.run_cli("connect")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["status"], "connected")
        self.assertEqual(data["serial"], target)

        android_key = self.home / ".android" / "adbkey"
        android_pub = self.home / ".android" / "adbkey.pub"
        self.assertEqual(android_key.read_text(encoding="utf-8"), "ARCHIVE-KEY\n")
        self.assertEqual(android_pub.read_text(encoding="utf-8"), "ARCHIVE-PUB\n")
        self.assert_key_perms(android_key)
        self.assert_key_perms(android_pub)

        calls = self.read_calls()
        self.assertIn(["connect", target], calls)
        self.assertIn(["devices"], calls)

    def test_connect_does_not_overwrite_different_local_key(self):
        host, port = "10.0.0.8", 39001
        target = f"{host}:{port}"
        archive_dir, _ = self.write_archive(host, port, target)
        self.write_state(connect_ok=[target])

        android_dir = self.home / ".android"
        android_dir.mkdir(parents=True, exist_ok=True)
        (android_dir / "adbkey").write_text("LOCAL-DIFFERENT-KEY\n", encoding="utf-8")
        (android_dir / "adbkey.pub").write_text("LOCAL-DIFFERENT-PUB\n", encoding="utf-8")

        proc = self.run_cli("connect")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(
            (android_dir / "adbkey").read_text(encoding="utf-8"), "LOCAL-DIFFERENT-KEY\n"
        )
        self.assertEqual(
            (android_dir / "adbkey.pub").read_text(encoding="utf-8"), "LOCAL-DIFFERENT-PUB\n"
        )
        # Archive untouched as well.
        self.assertEqual(
            (archive_dir / "keys" / "adbkey").read_text(encoding="utf-8"), "ARCHIVE-KEY\n"
        )

    def test_connect_failure_exit2(self):
        host, port = "10.0.0.99", 39009
        target = f"{host}:{port}"
        self.write_archive(host, port, target)

        proc = self.run_cli("connect")
        self.assertEqual(proc.returncode, 2)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "unreachable")


    def test_connect_target_success_without_archive(self):
        target = "127.0.0.1:25600"
        self.write_state(connect_ok=[target])

        proc = self.run_cli("connect", "--target", target)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["status"], "connected")
        self.assertEqual(data["serial"], target)
        self.assertEqual(data["target"], target)
        # --target never writes the archive.
        self.assertFalse((self.home / ".adbd" / "connection.json").exists())
        self.assertIn(["connect", target], self.read_calls())

    def test_connect_target_unreachable_exit2(self):
        proc = self.run_cli("connect", "--target", "10.0.0.9:5555")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "unreachable")

    def test_connect_target_bad_args_exit4(self):
        proc = self.run_cli("connect", "--target", "10.0.0.9")
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "bad_args")
        self.assertEqual(self.read_calls(), [])


class PairTests(AdbdTestCase):
    def test_pair_success_saves_credentials_without_code(self):
        _, port = self.start_listener()
        connect_port = 39002
        addr = f"127.0.0.1:{port}"
        code = "012345"
        self.write_state(
            pair_ok=[f"{addr} {code}"],
            connect_ok=[f"127.0.0.1:{connect_port}"],
        )
        text = f"配对：adb pair {addr} {code}\n连接：adb connect 127.0.0.1:{connect_port}\n"

        proc = self.run_cli("pair", text)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["status"], "connected")
        self.assertEqual(data["serial"], f"127.0.0.1:{connect_port}")
        self.assertEqual(data["saved"], "1")

        d = self.home / ".adbd"
        self.assert_dir_700(d)
        conn_path = d / "connection.json"
        self.assertTrue(conn_path.is_file())
        self.assert_key_perms(conn_path)
        conn = json.loads(conn_path.read_text(encoding="utf-8"))
        self.assertEqual(conn["host"], "127.0.0.1")
        self.assertEqual(conn["port"], connect_port)
        self.assertEqual(conn["serial"], f"127.0.0.1:{connect_port}")
        self.assertIn("updated_at", conn)
        self.assertNotIn("code", conn)
        self.assertNotIn("pair_code", conn)

        keys = d / "keys"
        self.assertTrue(keys.is_dir())
        for name in ("adbkey", "adbkey.pub"):
            key_file = keys / name
            self.assertTrue(key_file.is_file(), f"missing {key_file}")
            self.assert_key_perms(key_file)

        # The 6-digit pairing code must not be persisted anywhere under HOME.
        for path in self.home.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                self.assertNotIn(code.encode(), content, f"pairing code leaked into {path}")

        calls = self.read_calls()
        self.assertIn(["pair", addr, code], calls)
        self.assertIn(["connect", f"127.0.0.1:{connect_port}"], calls)

    def test_pair_json_output(self):
        _, port = self.start_listener()
        connect_port = 39022
        addr = f"127.0.0.1:{port}"
        code = "000777"
        self.write_state(
            pair_ok=[f"{addr} {code}"],
            connect_ok=[f"127.0.0.1:{connect_port}"],
        )
        text = f"配对：adb pair {addr} {code}\n连接：adb connect 127.0.0.1:{connect_port}"
        proc = self.run_cli("pair", text, "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["status"], "connected")
        self.assertEqual(payload["port"], connect_port)
        self.assertTrue(payload["saved"])

    def test_pair_only_pair_line_exit4(self):
        _, port = self.start_listener()
        addr = f"127.0.0.1:{port}"
        code = "123456"
        self.write_state(pair_ok=[f"{addr} {code}"])
        text = f"配对：adb pair {addr} {code}\n"

        proc = self.run_cli("pair", text)
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["status"], "need_connect_addr")
        self.assertEqual(data["host"], "127.0.0.1")
        self.assertEqual(data["pair_port"], str(port))
        self.assertFalse((self.home / ".adbd" / "connection.json").exists())

        calls = self.read_calls()
        self.assertIn(["pair", addr, code], calls)
        self.assertFalse(any(call and call[0] == "connect" for call in calls))

    def test_pair_unreachable_exit2(self):
        port = self.unused_port()
        addr = f"127.0.0.1:{port}"
        code = "123456"
        self.write_state(pair_ok=[f"{addr} {code}"])
        text = f"配对：adb pair {addr} {code}\n连接：adb connect 127.0.0.1:39999\n"

        proc = self.run_cli("pair", text)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "unreachable")
        self.assertEqual(self.read_calls(), [])

    def test_pair_failure_exit3(self):
        _, port = self.start_listener()
        addr = f"127.0.0.1:{port}"
        code = "123456"
        self.write_state(pair_ok=[])  # fake adb pair fails
        text = f"配对：adb pair {addr} {code}\n连接：adb connect 127.0.0.1:39998\n"

        proc = self.run_cli("pair", text)
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "pair_failed")
        calls = self.read_calls()
        self.assertIn(["pair", addr, code], calls)
        self.assertFalse(any(call and call[0] == "connect" for call in calls))
        self.assertFalse((self.home / ".adbd" / "connection.json").exists())

    def test_pair_text_without_pair_lines_exit3(self):
        proc = self.run_cli("pair", "没有配对命令的文本")
        self.assertEqual(proc.returncode, 3)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["error"], "no_pair_info")

    def test_pair_falls_back_to_next_reachable_group(self):
        closed_port = self.unused_port()
        _, port1 = self.start_listener()  # reachable, but pair will fail
        _, port2 = self.start_listener()  # reachable, pair+connect succeed
        connect_port = 39005
        addr1 = f"127.0.0.1:{port1}"
        addr2 = f"127.0.0.1:{port2}"
        self.write_state(
            pair_ok=[f"{addr2} 333333"],
            connect_ok=[f"127.0.0.1:{connect_port}"],
        )
        text = (
            f"1. 配对：adb pair 127.0.0.1:{closed_port} 111111\n"
            f"1. 连接：adb connect 127.0.0.1:39003\n"
            f"2. 配对：adb pair {addr1} 222222\n"
            f"2. 连接：adb connect 127.0.0.1:39004\n"
            f"3. 配对：adb pair {addr2} 333333\n"
            f"3. 连接：adb connect 127.0.0.1:{connect_port}\n"
        )
        proc = self.run_cli("pair", text)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["serial"], f"127.0.0.1:{connect_port}")

        calls = self.read_calls()
        pair_addrs = [call[1] for call in calls if call and call[0] == "pair"]
        self.assertEqual(pair_addrs, [addr1, addr2])
        conn = json.loads((self.home / ".adbd" / "connection.json").read_text(encoding="utf-8"))
        self.assertEqual(conn["port"], connect_port)

    def test_pair_cli_options_direct(self):
        _, port = self.start_listener()
        connect_port = 39006
        addr = f"127.0.0.1:{port}"
        self.write_state(
            pair_ok=[f"{addr} 000777"],
            connect_ok=[f"127.0.0.1:{connect_port}"],
        )
        proc = self.run_cli(
            "pair",
            "--host",
            "127.0.0.1",
            "--pair-port",
            str(port),
            "--code",
            "000777",
            "--connect-port",
            str(connect_port),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        calls = self.read_calls()
        self.assertIn(["pair", addr, "000777"], calls)
        conn = json.loads((self.home / ".adbd" / "connection.json").read_text(encoding="utf-8"))
        self.assertEqual(conn["port"], connect_port)


class SaveTests(AdbdTestCase):
    def test_save_command_creates_archive(self):
        android_dir = self.home / ".android"
        android_dir.mkdir()
        (android_dir / "adbkey").write_text("LOCAL-KEY\n", encoding="utf-8")
        (android_dir / "adbkey.pub").write_text("LOCAL-PUB\n", encoding="utf-8")

        proc = self.run_cli(
            "save",
            "--host",
            "192.168.1.20",
            "--port",
            "5555",
            "--serial",
            "192.168.1.20:5555",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = self.parse_kv(proc.stdout)
        self.assertEqual(data["status"], "saved")
        self.assertEqual(data["host"], "192.168.1.20")

        d = self.home / ".adbd"
        self.assert_dir_700(d)
        keys = d / "keys"
        self.assertTrue(keys.is_dir())
        self.assertEqual((keys / "adbkey").read_text(encoding="utf-8"), "LOCAL-KEY\n")
        self.assertEqual((keys / "adbkey.pub").read_text(encoding="utf-8"), "LOCAL-PUB\n")
        self.assert_key_perms(keys / "adbkey")
        self.assert_key_perms(keys / "adbkey.pub")

        conn_path = d / "connection.json"
        self.assert_key_perms(conn_path)
        conn = json.loads(conn_path.read_text(encoding="utf-8"))
        self.assertEqual(conn["host"], "192.168.1.20")
        self.assertEqual(conn["port"], 5555)
        self.assertEqual(conn["serial"], "192.168.1.20:5555")
        self.assertIn("updated_at", conn)
        self.assertEqual(set(conn.keys()), {"host", "port", "serial", "updated_at"})

    def test_save_generates_keys_via_keygen_when_missing(self):
        proc = self.run_cli(
            "save",
            "--host",
            "10.0.0.3",
            "--port",
            "5555",
            "--serial",
            "10.0.0.3:5555",
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        keys = self.home / ".adbd" / "keys"
        self.assertTrue((keys / "adbkey").is_file())
        self.assertTrue((keys / "adbkey.pub").is_file())
        self.assert_key_perms(keys / "adbkey")
        calls = self.read_calls()
        self.assertTrue(any(call and call[0] == "keygen" for call in calls))

    def test_bad_args_exit4(self):
        for args in (
            ("save",),
            ("save", "--host", "1.2.3.4", "--port", "notaport", "--serial", "x"),
            ("pair",),
            ("pair", "--host", "1.2.3.4", "--pair-port", "5555", "--code", "12345"),
        ):
            proc = self.run_cli(*args)
            self.assertEqual(proc.returncode, 4, f"args={args} out={proc.stdout}")
            data = self.parse_kv(proc.stdout)
            self.assertEqual(data["error"], "bad_args", f"args={args}")


class EnvironmentTests(AdbdTestCase):
    def test_no_adb_exit5_for_all_commands(self):
        env = self.base_env.copy()
        env["PATH"] = str(self.emptybin)
        for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            env.pop(key, None)
        cases = [
            ("status",),
            ("connect",),
            ("pair", "配对：adb pair 1.2.3.4:5555 123456"),
            ("save", "--host", "1.2.3.4", "--port", "5555", "--serial", "1.2.3.4:5555"),
        ]
        for args in cases:
            proc = self.run_cli(*args, env=env)
            self.assertEqual(proc.returncode, 5, f"args={args} out={proc.stdout}")
            data = self.parse_kv(proc.stdout)
            self.assertEqual(data["error"], "no_adb", f"args={args}")

        proc = self.run_cli("status", "--json", env=env)
        self.assertEqual(proc.returncode, 5)
        self.assertEqual(json.loads(proc.stdout)["error"], "no_adb")

    def test_adb_lookup_sdk_locations(self):
        self.write_state(devices=["10.1.1.1:5555"])
        env = self.base_env.copy()
        env["PATH"] = str(self.emptybin)
        for key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            env.pop(key, None)

        # ~/android-sdk/platform-tools/adb
        sdk_home = self.home / "android-sdk" / "platform-tools"
        self._write_fake_adb(sdk_home / "adb")
        proc = self.run_cli("status", env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "status=connected serial=10.1.1.1:5555")
        shutil.rmtree(self.home / "android-sdk")

        # ANDROID_HOME/platform-tools/adb
        sdk2 = self.tmp / "sdk2" / "platform-tools"
        self._write_fake_adb(sdk2 / "adb")
        env_home = dict(env, ANDROID_HOME=str(self.tmp / "sdk2"))
        proc = self.run_cli("status", env=env_home)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        shutil.rmtree(self.tmp / "sdk2")

        # ANDROID_SDK_ROOT/platform-tools/adb
        sdk3 = self.tmp / "sdk3" / "platform-tools"
        self._write_fake_adb(sdk3 / "adb")
        env_root = dict(env, ANDROID_SDK_ROOT=str(self.tmp / "sdk3"))
        proc = self.run_cli("status", env=env_root)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_cli_is_executable_with_shebang(self):
        self.assertTrue(os.access(CLI_PATH, os.X_OK), "cli/adbd must be executable")
        proc = self.run_cli("--help", use_executable=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("usage", proc.stdout.lower())

        self.write_state(devices=["192.168.9.9:5555"])
        proc = self.run_cli("status", use_executable=True)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(proc.stdout.strip(), "status=connected serial=192.168.9.9:5555")


if __name__ == "__main__":
    unittest.main()