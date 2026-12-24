#!/usr/bin/env python3
"""API 测试脚本：对运行中的 argbd 做端到端检查。

用法:
    python3 test_api.py [base_url]     # 默认 http://127.0.0.1:26666
注意: 测试会真实改灯，结束后会恢复为关灯（effect=off）。
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:26666").rstrip("/")
PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS  %s" % name)
    else:
        FAIL += 1
        print("  FAIL  %s  %s" % (name, detail))


def req(path, patch=None, raw=None, timeout=6):
    data = None
    headers = {}
    if patch is not None:
        data = json.dumps(patch).encode()
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode())
        except Exception:
            return exc.code, {}


def wait(sec):
    time.sleep(sec)


def main():
    print("Target:", BASE)

    print("[1] 基础接口")
    code, health = req("/api/health")
    check("GET /api/health 200 & ok", code == 200 and health.get("ok") is True, str(health))
    check("device_connected true", health.get("device_connected") is True, str(health))

    code, eff = req("/api/effects")
    ids = {e["id"] for e in eff.get("effects", [])}
    check("GET /api/effects 返回 11 个灯效", code == 200 and len(ids) == 11, str(ids))
    check("包含基础/炫彩/更多分组",
          {g["id"] for g in eff.get("groups", [])} == {"basic", "fancy", "more"})
    disabled = {e["id"] for e in eff.get("effects", []) if e.get("disabled")}
    check("audio/input 标记为未开放", disabled == {"audio", "input"}, str(disabled))

    code, snap = req("/api/state")
    st = snap.get("state", {})
    dev = snap.get("device", {})
    check("GET /api/state 形状完整",
          code == 200 and snap.get("ok") and isinstance(st.get("effect"), str)
          and st.get("power") == (st.get("effect") != "off"), str(snap)[:160])
    check("设备信息 128 LED / 64+64 / fw 0011",
          dev.get("leds") == 128 and dev.get("zones") == [64, 64] and dev.get("fw") == "0011",
          str(dev))
    check("connected true", dev.get("connected") is True, str(dev))

    print("[2] 静态颜色帧")
    code, snap = req("/api/state", {"effect": "static", "color": "#ff0000", "brightness": 100})
    check("POST static red 200", code == 200 and snap["state"]["effect"] == "static", str(snap)[:120])
    wait(0.4)
    code, fr = req("/api/frame")
    check("/api/frame 128 色", code == 200 and len(fr.get("colors", [])) == 128)
    check("整帧为 #ff0000", all(c == "#ff0000" for c in fr.get("colors", [])),
          str(fr.get("colors", [])[:4]))

    code, snap = req("/api/state", {"brightness": 50})
    wait(0.4)
    code, fr = req("/api/frame")
    check("亮度 50% → #7f0000", all(c == "#7f0000" for c in fr.get("colors", [])),
          str(fr.get("colors", [])[:4]))

    code, snap = req("/api/state", {"color": "00ff00", "brightness": 100})
    check("颜色输入无 # 也可 (00ff00)", code == 200 and snap["state"]["color"] == "#00ff00")
    wait(0.4)
    code, fr = req("/api/frame")
    check("整帧为 #00ff00（G,R,B 映射）", all(c == "#00ff00" for c in fr.get("colors", [])),
          str(fr.get("colors", [])[:4]))

    print("[3] 动态灯效 & 帧变化")
    code, snap = req("/api/state", {"effect": "rainbow", "brightness": 100, "speed": 80})
    wait(0.45)
    _, fr1 = req("/api/frame")
    seq1 = fr1.get("seq")
    wait(0.45)
    _, fr2 = req("/api/frame")
    check("rainbow 帧随时间变化", fr1.get("colors") != fr2.get("colors"))
    check("seq 递增", fr2.get("seq", 0) > (seq1 or 0), "%s -> %s" % (seq1, fr2.get("seq")))
    check("rainbow 空间渐变（多色）", len(set(fr1.get("colors", []))) > 20,
          str(len(set(fr1.get("colors", [])))))

    enabled = [e["id"] for e in eff["effects"] if not e.get("disabled")]
    for effect in enabled:
        code, snap = req("/api/state", {"effect": effect, "brightness": 100})
        if effect == "smart":
            wait(1.2)
        else:
            wait(0.35)
        _, fr = req("/api/frame")
        ok = (code == 200 and snap.get("state", {}).get("effect") == effect
              and len(fr.get("colors", [])) == 128)
        check("灯效 %-10s 可切换并出帧" % effect, ok,
              "%s %s" % (code, snap.get("error", "")))

    print("[4] 参数与校验")
    code, snap = req("/api/state", {"effect": "wave", "direction": "reverse",
                                    "wave_length": 40, "speed": 60})
    check("wave reverse accepted",
          code == 200 and snap["state"]["direction"] == "reverse"
          and snap["state"]["wave_length"] == 40, str(snap.get("error", "")))
    code, resp = req("/api/state", {"color": "nope"})
    check("非法颜色 → 400", code == 400 and "color" in resp.get("error", ""), str(resp))
    code, resp = req("/api/state", {"brightness": "abc"})
    check("非法亮度 → 400", code == 400 and "brightness" in resp.get("error", ""), str(resp))
    code, resp = req("/api/state", {"effect": "audio"})
    check("未开放灯效 → 400", code == 400 and "audio" in resp.get("error", ""), str(resp))
    code, resp = req("/api/state", {"effect": "whatever"})
    check("未知灯效 → 400", code == 400, str(resp))
    code, resp = req("/api/state", {"direction": "up"})
    check("非法方向 → 400", code == 400, str(resp))
    code, resp = req("/api/state", raw=b"{not json")
    check("非法 JSON → 400", code == 400, str(resp))
    code, snap = req("/api/state", {"brightness": 999, "wave_length": 1})
    check("数值裁剪 brightness→100 wave_length→8",
          code == 200 and snap["state"]["brightness"] == 100
          and snap["state"]["wave_length"] == 8, str(snap.get("state")))

    print("[5] 关灯记忆 & 总开关")
    code, snap = req("/api/state", {"effect": "static", "color": "#ffaa00"})
    code, snap = req("/api/state", {"power": False})
    state = snap.get("state", {})
    check("power=false → effect=off & last_effect 保留",
          code == 200 and state.get("effect") == "off" and state.get("power") is False
          and state.get("last_effect") == "static", str(state)[:200])
    wait(0.4)
    _, fr = req("/api/frame")
    check("关灯后整帧 #000000", all(c == "#000000" for c in fr.get("colors", [])),
          str(fr.get("colors", [])[:4]))
    code, snap = req("/api/state", {"power": True})
    check("power=true → 恢复 last_effect=static",
          code == 200 and snap["state"]["effect"] == "static" and snap["state"]["power"] is True,
          str(snap.get("state", {}).get("effect")))
    code, snap = req("/api/state", {"effect": "off"})
    check("effect=off → power false", code == 200 and snap["state"]["power"] is False)

    print("[6] 404")
    code, _ = req("/api/nope")
    check("未知 API → 404", code == 404)

    # 收尾：关灯
    req("/api/state", {"power": False})
    print("\nRESULT: %d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())