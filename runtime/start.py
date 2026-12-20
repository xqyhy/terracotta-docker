# SPDX-License-Identifier: AGPL-3.0-or-later
"""Create the room configuration as the same UID that runs Terracotta."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from urllib.parse import urlsplit

import health
from hmcl_nodes import load_nodes

SERVER = "/usr/local/bin/terracotta-server"


def settings(env):
    port = env.get("MC_PORT", "25565").strip()
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise SystemExit("MC_PORT 必须是 1 到 65535 的端口号。")
    cfg = {"port": int(port)}
    code = env.get("ROOM_CODE", "").strip().upper()
    if code:
        if not re.fullmatch(r"U/[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}", code):
            raise SystemExit("TC2_ROOM_CODE 应为空或程序生成的完整联机码。")
        cfg["code"] = code
    extra = env.get("PUBLIC_SERVERS", "")
    servers = list(dict.fromkeys(v.strip() for v in extra.split(",") if v.strip()))
    for url in servers:
        try:
            parsed = urlsplit(url)
            if not parsed.hostname or not parsed.scheme or any(c.isspace() for c in url):
                raise ValueError
            # Trigger validation of the optional port without printing the URI.
            _ = parsed.port
        except ValueError:
            raise SystemExit("PUBLIC_SERVERS 应使用英文逗号分隔完整的 EasyTier 节点地址。") from None
    cfg["public_servers"] = servers
    return cfg


def write_config(cfg, directory):
    fd, name = tempfile.mkstemp(prefix="terracotta-", suffix=".toml", dir=directory)
    path = Path(name)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as dest:
        for key, value in cfg.items():
            dest.write(f"{key} = {json.dumps(value, ensure_ascii=False)}\n")
    with path.open("rb") as src:
        if tomllib.load(src) != cfg:
            raise SystemExit("临时配置写入后校验失败。")
    return path


STOP = threading.Event()
CODE = re.compile(r"U/[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}")


def stop_child(proc):
    if proc.poll() is None:
        try:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=3)


def output(stream, current):
    for line in stream:
        # Capture the vendor-generated code only in RAM for one possible in-container retry.
        if not current and (match := CODE.search(line)):
            current.append(match[0])
        if "玩家加入:" in line:
            print("[房间] 有访客加入")
        elif "提示: 如需固定联机码" in line:
            print("[房间] 随机码仅在当前容器运行期间保留。")
        elif "配置文件中的联机码无效" in line:
            print("[房间] 固定联机码无效，请检查 TC2_ROOM_CODE。")
        elif "使用固定联机码:" not in line and "联机码已固定" not in line:
            print(line, end="", flush=True)


def run_once(cfg, current, allow_retry, fallback=False):
    path = write_config(cfg, "/tmp")
    health.STATUS.unlink(missing_ok=True)
    child_env = {**os.environ, "RUST_LOG": "terracotta_server=info"}
    child_env.pop("ROOM_CODE", None)
    if fallback and os.getenv("RETRY_SYSTEM_ROUTE", "false").lower() == "true":
        child_env["ET_BIND_DEVICE"] = "false"
        print("[TC2.1] 本轮重试让系统选择出口网卡，宿主机网络设置不变。")
    proc = subprocess.Popen([SERVER, "--config", str(path)], start_new_session=True,
                            env=child_env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    reader = threading.Thread(target=output, args=(proc.stdout, current), daemon=True)
    reader.start()
    try:
        last, printed = None, 0
        failures = 0
        due = time.monotonic() + 6
        while not STOP.wait(0.5):
            if proc.poll() is not None:
                return "exited"
            if time.monotonic() < due:
                continue
            sample = health.inspect_server(proc.pid, cfg["port"])
            if proc.poll() is not None or STOP.is_set():
                break
            health.publish(sample)
            message = health.summary(sample)
            now = time.monotonic()
            if message != last or now - printed >= 60:
                print(message, flush=True)
                last, printed = message, now
            failures = failures + 1 if health.may_recover(sample) else 0
            if failures == 1:
                print(health.local_resources(proc.pid), flush=True)
            if allow_retry and current and failures >= 3 and not STOP.is_set():
                # A guest can arrive while the local management interface is timing out.
                found = health.locate(proc.pid)
                if found and health.room_status(found[2], cfg["port"]) == ("OK", 0):
                    print("[诊断] 三项 RPC 连续三轮超时且房间无人，保留原码重启一次陶瓦进程。")
                    return "retry"
                failures = 0
            due = now + 15
        return "stopped" if STOP.is_set() else "exited"
    finally:
        stop_child(proc)
        reader.join(timeout=1)
        path.unlink(missing_ok=True)
        health.STATUS.unlink(missing_ok=True)


def main():
    print("[TC2.1] 陶瓦联机容器已启动，UTC " + time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()), flush=True)
    cfg = settings(os.environ)
    if sys.argv[1:] == ["--check"]:
        path = write_config(cfg, "/tmp")
        ok = (os.geteuid() == 65532 and path.stat().st_uid == os.geteuid()
              and path.stat().st_mode & 0o777 == 0o600 and os.access(SERVER, os.X_OK))
        path.unlink()
        if not ok:
            raise SystemExit("构建自检失败，请检查配置所有者或可执行权限。")
        print("非 root 用户创建并读取配置成功。")
        return
    mode = "固定" if "code" in cfg else "随机"
    print(f"配置读取成功，游戏端口 {cfg['port']}，联机码模式为{mode}。")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: STOP.set())
    if cfg["public_servers"]:
        print("[节点] 已加载手动指定的公共入口数", len(cfg["public_servers"]))
    if os.getenv("HMCL_NODES", "true").lower() == "true":
        extra = load_nodes(os.getenv("HMCL_REGION", "CN").strip())
        if extra is None:
            print("[节点] HMCL 列表暂时不可用，继续使用内置节点和手动配置。")
        else:
            appended = [v for v in extra if v not in cfg["public_servers"]]
            cfg["public_servers"].extend(appended)
            print(f"[节点] 本次从 HMCL 官方列表补充 {len(appended)} 个节点。")
    retry = os.getenv("RECOVER_ONCE", "false").lower() == "true"
    if not retry:
        print("[TC2.1] 管理查询超时仅告警，不会触发进程重启。")
    current = [cfg["code"]] if "code" in cfg else []
    fallback = False
    while not STOP.is_set():
        state = run_once(cfg, current, retry, fallback)
        if state == "exited":
            raise SystemExit(1)
        if state != "retry":
            break
        retry = False
        fallback = True
        cfg["code"] = current[0]


if __name__ == "__main__":
    main()
