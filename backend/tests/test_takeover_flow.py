"""人工接管全链路验收脚本（针对运行中的 uvicorn 发真实 HTTP 请求）。

覆盖需求中的每个验收点：
1. 三种失败形态（服务失败/类别为空/回包中断）均生成凭据并保留原因；
2. 待办展示无有效候选原因；
3. 专员领取互斥，领取事实与模型原因可回查；
4. 离线决定与迟到回包并发确认时仅保留一次有效分类，未采纳材料明确；
5. 交回纠错工作台幂等，纠错凭证保留受理证据；
6. 人工领取后的任何模型回包仍能按推理尝试号回查；
7. 一笔案例最终仅有一个可用于纠错的分类结果。

用法：python -I test_takeover_flow.py [base_url]
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8011"

PASS = 0
FAILURES: list[str] = []


def call(method: str, path: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "message": f"HTTP {exc.code}: {exc.read().decode('utf-8')}"}


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS
    if condition:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAILURES.append(f"{name} {detail}")
        print(f"  ✗ {name} {detail}")


def unique_case(tag: str) -> str:
    import random
    return f"E2E-{tag}-{random.randint(1000, 9999)}"


print("== 场景 A：三种失败形态生成凭据并保留原因 ==")
for mode, reason_keyword in [
    ("service_failure", "服务调用失败"),
    ("empty_category", "类别为空"),
    ("interrupted", "回包中断"),
]:
    case_id = unique_case(mode)
    res = call("POST", "/api/takeover/predictions", {
        "case_id": case_id, "text": "无法归类的原文，模型给不出候选", "mode": mode,
    })
    check(f"[{mode}] 接口成功且生成凭据", res.get("ok") and res["data"].get("voucher"),
          json.dumps(res, ensure_ascii=False))
    voucher = res["data"]["voucher"]
    check(f"[{mode}] 凭据保留失败原因", reason_keyword in voucher["失败原因"], voucher.get("失败原因"))
    check(f"[{mode}] 凭据绑定推理尝试号", bool(voucher["推理尝试号"]) and case_id in voucher["推理尝试号"])
    check(f"[{mode}] 凭据留存原回执编号", bool(voucher["原始回执编号"]))
    receipt = res["data"]["receipt"]
    check(f"[{mode}] 回执行候选为空", receipt["候选类别"] == "", receipt.get("候选类别"))
    # 按尝试号回查原始回执
    traced = call("GET", "/api/takeover/receipts/by-attempt/" +
                  urllib.request.quote(voucher["推理尝试号"], safe=""))
    check(f"[{mode}] 按尝试号回查回执", traced.get("ok") and traced["data"]["receipt"]["回执编号"]
          == voucher["原始回执编号"])

print("== 场景 B：正常候选不生成凭据 ==")
case_normal = unique_case("NORMAL")
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_normal, "text": "我的账单扣费有疑问", "mode": "normal",
})
check("正常候选无凭据", res["ok"] and res["data"]["voucher"] is None)
check("正常候选回执有类别", res["data"]["receipt"]["候选类别"] != "")

print("== 场景 C：待办列表显示无有效候选原因 ==")
todos = call("GET", "/api/takeover/todos")
items = todos["data"]["items"]
check("待办只含待处理/已领取凭据", all(i["status"] in ("待处理", "已领取") for i in items))
case_todo = unique_case("TODO")
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_todo, "text": "页面请求中断了", "mode": "interrupted",
})
voucher_id = res["data"]["voucher"]["id"]
todos = call("GET", "/api/takeover/todos")
target = next((i for i in todos["data"]["items"] if i["id"] == voucher_id), None)
check("新凭据出现在待办", target is not None)
check("待办直接展示失败原因", target and "回包中断" in target["失败原因"])

print("== 场景 D：领取互斥 + 领取事实留存 ==")
claim1 = call("POST", f"/api/takeover/vouchers/{voucher_id}/claim", {"owner": "专员甲"})
check("首次领取成功", claim1["ok"] and claim1["data"]["voucher"]["领取人"] == "专员甲")
claim2 = call("POST", f"/api/takeover/vouchers/{voucher_id}/claim", {"owner": "专员乙"})
check("二次领取被拒绝", not claim2["ok"] and "不能重复领取" in claim2["message"], claim2.get("message"))
trace = call("GET", f"/api/takeover/vouchers/{voucher_id}/trace")
tv = trace["data"]["voucher"]
check("回查可见领取人", tv["领取人"] == "专员甲")
check("回查可见领取时间", bool(tv["领取时间"]))
check("受理证据含模型无法归类原因", "回包中断" in tv["受理证据"])
check("受理证据含原推理尝试号", tv["推理尝试号"] in tv["受理证据"])

print("== 场景 E：离线决定 + 迟到回包并发确认，仅一次有效分类 ==")
case_conc = unique_case("CONC")
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_conc, "text": "无法归类文本", "mode": "empty_category",
})
vid = res["data"]["voucher"]["id"]
first_attempt = res["data"]["voucher"]["推理尝试号"]
call("POST", f"/api/takeover/vouchers/{vid}/claim", {"owner": "专员王岚"})

# 近乎并发：离线决定与模型迟到回包同时送达
def decide():
    return call("POST", f"/api/takeover/vouchers/{vid}/decision",
                {"owner": "专员王岚", "category": "人工核验类别", "note": "离线复核结论"})

def late():
    return call("POST", f"/api/takeover/vouchers/{vid}/late-receipt",
                {"mode": "normal", "category": "模型迟到类别"})

with ThreadPoolExecutor(max_workers=2) as pool:
    r_decide, r_late = list(pool.map(lambda f: f(), [decide, late]))

print(f"    离线决定回执 ok={r_decide.get('ok')} msg={r_decide.get('message')}")
print(f"    迟到回包回执 ok={r_late.get('ok')} adopted={r_late.get('data', {}).get('adopted')}")
check("两条请求都被受理（无 500）", r_decide.get("ok") and r_late.get("ok"),
      f"{r_decide} | {r_late}")

trace = call("GET", f"/api/takeover/vouchers/{vid}/trace")
v = trace["data"]["voucher"]
receipts = trace["data"]["receipts"]
check("凭据状态为已接管决定", v["status"] == "已接管决定", v["status"])
check("唯一有效分类是人工决定", v["决定类别"] == "人工核验类别" and v["决定来源"] == "人工接管",
      f"{v.get('决定类别')}/{v.get('决定来源')}")
# 迟到回包是新尝试号，首尝试号不变
late_receipt = next((r for r in receipts if r["推理尝试号"] != first_attempt), None)
check("迟到回包生成新推理尝试号", late_receipt is not None and "#ATT-2" in late_receipt["推理尝试号"])
check("凭据仍指向原首尝试号", v["推理尝试号"] == first_attempt)
check("迟到回包可按新尝试号回查",
      call("GET", "/api/takeover/receipts/by-attempt/" +
           urllib.request.quote(late_receipt["推理尝试号"], safe=""))["ok"])
check("迟到回包标记未采纳", late_receipt["是否采纳"] == "未采纳", late_receipt.get("是否采纳"))
check("未采纳材料明确列出", "模型迟到类别" in v["未采纳材料"] or "迟到" in v["未采纳材料"],
      v.get("未采纳材料"))
adopted_count = sum(1 for r in receipts if r["是否采纳"] == "已采纳")
check("回执中最多一个已采纳", adopted_count <= 1, f"adopted={adopted_count}")

print("== 场景 F：交回纠错工作台（幂等 + 保留证据）==")
hb1 = call("POST", f"/api/takeover/vouchers/{vid}/handback", {})
check("首次交回成功", hb1["ok"] and not hb1["data"]["reused"], hb1.get("message"))
fb = hb1["data"]["feedback"]
check("纠错凭证类别接续有效分类", fb["正确类别"] == "人工核验类别")
check("纠错凭证保留原推理尝试号", fb["预测编号"] == first_attempt)
check("纠错凭证保留受理证据", "凭据" in fb["附注"] and "ATT-1" in fb["附注"])
hb2 = call("POST", f"/api/takeover/vouchers/{vid}/handback", {})
check("重复交回复用同一凭证", hb2["ok"] and hb2["data"]["reused"]
      and hb2["data"]["feedback"]["登记编号"] == fb["登记编号"])

# 纠错工作台里该案例只有一条凭证
feedback_list = call("GET", "/api/feedback?size=200")
same_case_fb = [f for f in feedback_list["items"]
                if f.get("关联凭据编号") == v["登记编号"]]
check("纠错工作台仅一条该案例凭证", len(same_case_fb) == 1, f"count={len(same_case_fb)}")

trace = call("GET", f"/api/takeover/vouchers/{vid}/trace")
v2 = trace["data"]["voucher"]
check("凭据进入已交回纠错状态", v2["status"] == "已交回纠错")
check("回查可见纠错凭证", trace["data"]["feedback"] is not None
      and trace["data"]["feedback"]["登记编号"] == fb["登记编号"])
check("最终仅一个纠错可用分类", v2["决定类别"] == "人工核验类别"
      and len({r["候选类别"] for r in trace["data"]["receipts"] if r["是否采纳"] == "已采纳"}) <= 1)

print("== 场景 G：决定后不能再重复决定/领取 ==")
again = call("POST", f"/api/takeover/vouchers/{vid}/decision",
             {"owner": "专员王岚", "category": "另一个类别"})
check("第二个决定被拒绝", not again["ok"], again.get("message"))
again_claim = call("POST", f"/api/takeover/vouchers/{vid}/claim", {"owner": "专员王岚"})
check("已决凭据不能再领取", not again_claim["ok"], again_claim.get("message"))

print("== 场景 H：未领取不能决定；决定校验 ==")
case_h = unique_case("H")
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_h, "text": "无法归类", "mode": "service_failure",
})
hid = res["data"]["voucher"]["id"]
bad = call("POST", f"/api/takeover/vouchers/{hid}/decision",
           {"owner": "专员赵", "category": "类别X"})
check("未领取决定被拒绝", not bad["ok"] and "先领取" in bad["message"], bad.get("message"))
call("POST", f"/api/takeover/vouchers/{hid}/claim", {"owner": "专员赵"})
bad2 = call("POST", f"/api/takeover/vouchers/{hid}/decision",
            {"owner": "专员赵", "category": ""})
check("空类别决定被拒绝", not bad2["ok"] and "类别" in bad2["message"], bad2.get("message"))

print("== 场景 I：迟到回包在领取前到达且带有效候选，模型成为有效分类来源 ==")
case_i = unique_case("I")
res = call("POST", "/api/takeover/predictions", {
    "case_id": case_i, "text": "无法归类", "mode": "service_failure",
})
iid = res["data"]["voucher"]["id"]
r = call("POST", f"/api/takeover/vouchers/{iid}/late-receipt",
         {"mode": "normal", "category": "迟到有效类别"})
check("未领取时迟到有效回包被采纳", r["ok"] and r["data"]["adopted"], r.get("message"))
iv = call("GET", f"/api/takeover/vouchers/{iid}/trace")["data"]["voucher"]
check("有效分类来源为迟到模型回包", iv["决定来源"] == "迟到模型回包"
      and iv["决定类别"] == "迟到有效类别")

print(f"\n通过 {PASS} 项；失败 {len(FAILURES)} 项")
if FAILURES:
    print("失败明细：")
    for item in FAILURES:
        print(" -", item)
    sys.exit(1)
print("全部验收通过")
