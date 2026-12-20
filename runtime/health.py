# SPDX-License-Identifier: AGPL-3.0-or-later
"""Only report status and counts. Do not log CLI JSON or the EasyTier command line."""
import concurrent.futures
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

STATUS = Path("/tmp/terracotta-status.json")
OPS = ("connector", "node", "peer")
FINGERPRINT = bytes.fromhex("41574844863740595744924396998501")


def locate(parent):
    # Host networking does not share the host PID namespace. Still require our own child.
    for path in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            meta = (path.parent / "status").read_text()
            if not re.search(rf"^PPid:\s+{parent}$", meta, re.MULTILINE):
                continue
            argv = path.read_bytes().decode(errors="replace").split("\0")
            core = Path(argv[0])
            if core.name != "easytier-core" or not core.is_relative_to("/tmp/terracotta-server"):
                continue
            host = argv[argv.index("--hostname") + 1]
            match = re.fullmatch(r"scaffolding-mc-server-([0-9]{1,5})", host)
            rpc = int(argv[argv.index("-r") + 1])
            if match and 1 <= rpc <= 65535 and 1 <= int(match[1]) <= 65535:
                return core.with_name("easytier-cli"), rpc, int(match[1])
        except (OSError, ValueError, IndexError):
            continue
    return None


def query(cli, rpc, op):
    try:
        p = subprocess.run([str(cli), "-p", f"127.0.0.1:{rpc}", "-o", "json", op],
                           capture_output=True, timeout=8, stdin=subprocess.DEVNULL)
        if p.returncode:
            msg = p.stderr.lower()
            return ("timeout" if b"deadline" in msg or b"timeout" in msg else "error"), None
        result = json.loads(p.stdout)
        if op == "node":
            if not isinstance(result, dict):
                return "invalid", None
        elif not isinstance(result, list) or not all(isinstance(v, dict) for v in result):
            return "invalid", None
        return "OK", result
    except subprocess.TimeoutExpired:
        return "timeout", None
    except (ValueError, OSError):
        return "error", None


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def request(sock, method, data=b""):
    sock.sendall(bytes([len(method)]) + method + struct.pack(">I", len(data)) + data)
    status, length = struct.unpack(">BI", read_exact(sock, 5))
    if status != 0 or length > 262144:
        raise ValueError
    return read_exact(sock, length)


def room_status(port, minecraft):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
            if request(sock, b"c:ping", FINGERPRINT) != FINGERPRINT:
                return "ping-failed", None
            if request(sock, b"c:server_port") != struct.pack(">H", minecraft):
                return "port-mismatch", None
            profiles = json.loads(request(sock, b"c:player_profiles_list"))
            if not isinstance(profiles, list) or not all(isinstance(i, dict) for i in profiles):
                return "invalid", None
            if not any(i.get("kind") == "HOST" for i in profiles):
                return "invalid", None
            return "OK", sum(i.get("kind") == "GUEST" for i in profiles)
    except (OSError, ValueError, EOFError):
        return "failed", None


def tcp_status(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return "OK"
    except OSError:
        return "failed"


def link_state(connectors, pattern):
    if not connectors or not pattern:
        return "?"
    found = [v for v in connectors if pattern in str(v.get("url", ""))]
    if not found:
        return "?"
    if any(str(v.get("status")).upper() in ("0", "CONNECTED") for v in found):
        return "已连"
    if any(str(v.get("status")).upper() in ("2", "CONNECTING") for v in found):
        return "连接中"
    return "未连"


def local_resources(parent):
    prefix = "[TC2.1] 本机资源"
    try:
        p = Path("/proc", str(parent), "task", str(parent), "children")
        # Threads may have launched helper processes. Select only easytier-core.
        for pid in p.read_text().split():
            child = Path("/proc", pid)
            if (child / "comm").read_text().strip() != "easytier-core":
                continue
            limit = re.search(r"Max open files\s+(\S+)", (child / "limits").read_text())
            files = len(list((child / "fd").iterdir()))
            threads = len(list((child / "task").iterdir()))
            return f"{prefix} | EasyTier 线程={threads} 文件描述符={files}/{limit[1] if limit else '?'}"
    except OSError:
        pass
    return f"{prefix} | 本次无法读取计数"


def inspect_server(parent, minecraft):
    mc = tcp_status(minecraft)
    located = locate(parent)
    missing = {"mc": mc, "room": "unknown", "guests": None, "rpc": ["missing"] * 3,
               "connected": None, "total": None, "remote": None, "local": False}
    if not located:
        return missing
    cli, rpc, room = located
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(query, cli, rpc, op) for op in OPS]
        results = [job.result() for job in jobs]
    # Read profiles last. A guest can join during the wait for RPC replies.
    if locate(parent) != located:
        return missing
    room_state, guests = room_status(room, minecraft)
    conn, _, peers = [data for _, data in results]
    return {
        "mc": mc, "room": room_state, "guests": guests,
        "hmcl": link_state(conn, "https://terracotta.glavo.site/"),
        "manual": link_state(conn, os.getenv("PUBLIC_SERVERS", "").split(",")[0].strip()),
        "node2": link_state(conn, "etnode.zkitefly.eu.org/node2"),
        "rpc": [state for state, _ in results],
        "connected": None if conn is None else sum(
            str(item.get("status")).upper() in ("0", "CONNECTED") for item in conn),
        "total": None if conn is None else len(conn),
        "remote": None if peers is None else sum(
            bool(i.get("cost")) and i["cost"] != "Local" for i in peers),
        "local": any(i.get("cost") == "Local" for i in peers or []),
    }


def ready(s):
    if s["room"] != "OK" or s["mc"] != "OK" or s["rpc"] == ["missing"] * 3:
        return False
    if (s["guests"] or 0) > 0:
        return True
    return (s["rpc"] == ["OK"] * 3 and s["local"]
            and bool(s["connected"] or s["remote"]))


def may_recover(s):
    return s["rpc"] == ["timeout"] * 3 and s["room"] == "OK" and s["guests"] == 0


def summary(s):
    def count(key):
        return "?" if s[key] is None else str(s[key])
    if s["rpc"] == ["OK"] * 3:
        rpc = "OK"
        state = "等待连接"
        if ready(s):
            state = "可以试码"
    elif len(set(s["rpc"])) == 1:
        rpc = s["rpc"][0]
        state = "本机房间正常，外网待确认"
    else:
        rpc = ",".join(f"{op}={value}" for op, value in zip(OPS, s["rpc"]))
        state = "部分查询异常，外网待确认"
    if s["mc"] != "OK":
        state = "检查游戏端口"
    elif s["rpc"] == ["missing"] * 3:
        state = "未检测到 EasyTier"
    elif s["room"] != "OK":
        state = "检查房间服务"
    elif (s["guests"] or 0) > 0:
        state = "已有陶瓦访客"
        if s["rpc"] != ["OK"] * 3:
            state += "，管理查询异常"
    return (f"[诊断] {state} | RPC={rpc} 房间={s['room']} 游戏TCP={s['mc']} "
            f"首个手动入口={s.get('manual', '?')} HMCL入口={s.get('hmcl', '?')} 节点2={s.get('node2', '?')} "
            f"连接器={count('connected')}/{count('total')} 远程={count('remote')} "
            f"访客={count('guests')}")


def publish(s):
    # A single writer. Docker reads a recent sample without issuing duplicate RPC calls.
    with tempfile.NamedTemporaryFile("w", dir=STATUS.parent, delete=False,
                                     encoding="utf-8") as fp:
        json.dump({"time": time.monotonic(), "ok": ready(s), "message": summary(s)}, fp)
    os.replace(fp.name, STATUS)


def check():
    try:
        status = json.loads(STATUS.read_text(encoding="utf-8"))
        if 0 <= time.monotonic() - status["time"] < 55:
            print(status["message"])
            return 0 if status["ok"] else 1
    except (OSError, ValueError, KeyError, TypeError):
        pass
    print("[诊断] 等待首份检查结果或检查记录已过期")
    return 1


if __name__ == "__main__":
    sys.exit(check())
