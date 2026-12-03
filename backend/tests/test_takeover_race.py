"""并发安全专项：同一凭据并发领取/并发决定，验证仅一次生效。"""
from __future__ import annotations

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8011"


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


# 准备一条全新的待处理凭据
case_id = f"RACE-{__import__('random').randint(1000, 9999)}"
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_id, "text": "无法归类文本", "mode": "empty_category",
})
vid = res["data"]["voucher"]["id"]
print(f"凭据 {vid}（{case_id}）准备就绪，开始 10 路并发领取")

with ThreadPoolExecutor(max_workers=10) as pool:
    claims = list(pool.map(
        lambda i: call("POST", f"/api/takeover/vouchers/{vid}/claim",
                       {"owner": f"专员{i:02d}"}),
        range(10),
    ))
winners = [c for c in claims if c.get("ok")]
losers = [c for c in claims if not c.get("ok")]
print(f"领取成功 {len(winners)} 个，被拒 {len(losers)} 个")
assert len(winners) == 1, f"并发领取应恰好 1 人成功，实际 {len(winners)}"
assert all("不能重复领取" in c["message"] for c in losers)
winner_name = winners[0]["data"]["voucher"]["领取人"]
print(f"唯一领取人：{winner_name}")

# 同一人对已领取凭据并发提交决定，恰好一个生效
with ThreadPoolExecutor(max_workers=10) as pool:
    decisions = list(pool.map(
        lambda i: call("POST", f"/api/takeover/vouchers/{vid}/decision",
                       {"owner": winner_name, "category": f"类别{i}"}),
        range(10),
    ))
ok_decisions = [d for d in decisions if d.get("ok")]
print(f"并发决定成功 {len(ok_decisions)} 个，被拒 {10 - len(ok_decisions)} 个")
assert len(ok_decisions) == 1, f"并发决定应恰好 1 个生效，实际 {len(ok_decisions)}"

trace = call("GET", f"/api/takeover/vouchers/{vid}/trace")
v = trace["data"]["voucher"]
print(f"最终状态：{v['status']}，有效分类：{v['决定来源']}/{v['决定类别']}")
assert v["status"] == "已接管决定"
assert len(trace["data"]["receipts"]) >= 1
print("并发互斥专项通过：一笔案例仅一次领取、一个有效分类")
