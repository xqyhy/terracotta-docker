# SPDX-License-Identifier: AGPL-3.0-or-later
"""Get the same type of node list as HMCL, without sending any room data."""
import http.client
import json
import queue
import re
import threading

NODE = re.compile(
    r"https://terracotta\.glavo\.site/[0-9a-fA-F]{8}"
    r"(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
)


def filter_nodes(items, region):
    if not isinstance(items, list):
        raise ValueError
    # node1 and node2 at etnode.zkitefly.eu.org are already built into v0.1.1.
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        area = item.get("region") or ""
        if not isinstance(area, str) or area.strip().upper() not in ("", region.upper()):
            continue
        if isinstance(url, str) and NODE.fullmatch(url) and url not in result:
            result.append(url)
    return result[:8]


def load_nodes(region):
    responses = queue.Queue(maxsize=1)

    def fetch():
        conn = http.client.HTTPSConnection("terracotta.glavo.site", timeout=3)
        try:
            conn.request("GET", "/nodes", headers={"Accept": "application/json"})
            res = conn.getresponse()
            if res.status != 200:
                raise ValueError
            body = res.read(65537)
            if len(body) > 65536:
                raise ValueError
            responses.put(filter_nodes(json.loads(body), region))
        except (OSError, ValueError, http.client.HTTPException):
            responses.put(None)
        finally:
            conn.close()

    threading.Thread(target=fetch, daemon=True).start()
    try:
        return responses.get(timeout=4)
    except queue.Empty:
        return None
