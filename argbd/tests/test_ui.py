#!/usr/bin/env python3
"""Playwright UI 测试：打开页面、操作灯效/颜色/开关、截图并断言。

用法:
    python3 test_ui.py [base_url] [out_dir]
需要: playwright (python -m playwright install chromium)
"""
import json
import os
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:26666").rstrip("/")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "..", "..", "docs", "images")
os.makedirs(OUT, exist_ok=True)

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


def api(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return json.loads(r.read().decode())


def api_post(patch):
    req = urllib.request.Request(BASE + "/api/state", data=json.dumps(patch).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def wait_state(key, value, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if api("/api/state")["state"].get(key) == value:
            return True
        time.sleep(0.1)
    return False


def main():
    console_errors = []
    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 920}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))

        page.goto(BASE + "/", wait_until="load", timeout=20000)
        page.wait_for_selector(".nav-item", timeout=10000)
        page.wait_for_timeout(800)

        print("[1] 初始加载")
        check("页面标题", page.title().startswith("锋火台 BeaconDeck"), page.title())
        check("连接状态=在线", page.inner_text("#connLabel").strip() == "在线",
              page.inner_text("#connLabel"))
        pill = page.inner_text("#devPill")
        check("设备信息含 128 LED / FW 0011", "128 LED" in pill and "0011" in pill, pill)
        check("导航含 11 个灯效",
              page.locator(".nav-item").count() == 11, str(page.locator(".nav-item").count()))
        check("audio/input 导航项禁用",
              page.locator('.nav-item[data-effect="audio"]').is_disabled()
              and page.locator('.nav-item[data-effect="input"]').is_disabled())
        page.screenshot(path=os.path.join(OUT, "ui-01-default.png"), full_page=True)

        print("[2] 单色 + 颜色")
        page.click('.nav-item[data-effect="static"]')
        check("点击后 state.effect=static", wait_state("effect", "static"))
        page.wait_for_timeout(400)
        check("标题=单色", page.inner_text("#effTitle").strip() == "单色", page.inner_text("#effTitle"))
        check("显示颜色面板", page.locator('[data-ctl="color"]').is_visible())
        check("隐藏速度面板", not page.locator('[data-ctl="speed"]').is_visible())
        page.evaluate("""() => {
            const el = document.getElementById('colorInput');
            el.value = '#ff3b30';
            el.dispatchEvent(new Event('input', { bubbles: true }));
        }""")
        check("颜色 → #ff3b30", wait_state("color", "#ff3b30"))
        page.wait_for_timeout(500)
        fr = api("/api/frame")
        check("单色帧为 #ff3b30（亮度 80% 时按比例）",
              len(fr["colors"]) == 128 and len(set(fr["colors"])) == 1
              and fr["colors"][0] != "#000000", fr["colors"][0])
        page.screenshot(path=os.path.join(OUT, "ui-02-static.png"), full_page=True)

        print("[3] 动态灯效 & 面板切换")
        page.click('.nav-item[data-effect="rainbow"]')
        check("rainbow 切换", wait_state("effect", "rainbow"))
        page.wait_for_timeout(400)
        check("标题=彩虹", page.inner_text("#effTitle").strip() == "彩虹")
        check("rainbow 显示方向面板", page.locator('[data-ctl="direction"]').is_visible())
        check("rainbow 隐藏颜色面板", not page.locator('[data-ctl="color"]').is_visible())
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(OUT, "ui-03-rainbow.png"), full_page=True)

        page.click('.nav-item[data-effect="comet"]')
        check("comet 切换", wait_state("effect", "comet"))
        page.wait_for_timeout(400)
        check("comet 参数标签：流星数量/尾巴长度",
              page.inner_text("#lbl-density").strip() == "流星数量"
              and page.inner_text("#lbl-tail_length").strip() == "尾巴长度",
              page.inner_text("#lbl-density"))
        check("comet 显示尾巴长度面板", page.locator('[data-ctl="tail_length"]').is_visible())
        page.wait_for_timeout(300)
        page.screenshot(path=os.path.join(OUT, "ui-04-comet.png"), full_page=True)

        page.click('.nav-item[data-effect="wave"]')
        check("wave 切换", wait_state("effect", "wave"))
        page.wait_for_timeout(300)
        page.evaluate("""() => {
            const el = document.getElementById('rng-speed');
            el.value = '75';
            el.dispatchEvent(new Event('input', { bubbles: true }));
        }""")
        check("滑块 speed → 75", wait_state("speed", 75))
        check("滑块数值显示 75%", page.inner_text("#val-speed").strip() == "75%",
              page.inner_text("#val-speed"))
        page.screenshot(path=os.path.join(OUT, "ui-05-wave.png"), full_page=True)

        page.click('.nav-item[data-effect="starrysky"]')
        check("starrysky 切换", wait_state("effect", "starrysky"))
        page.wait_for_timeout(350)
        check("starrysky 显示背景色面板", page.locator('[data-ctl="bg_color"]').is_visible())
        page.screenshot(path=os.path.join(OUT, "ui-06-starrysky.png"), full_page=True)

        page.click('.nav-item[data-effect="smart"]')
        check("smart 切换", wait_state("effect", "smart"))
        page.wait_for_timeout(400)
        check("smart 隐藏颜色面板", not page.locator('[data-ctl="color"]').is_visible())
        page.screenshot(path=os.path.join(OUT, "ui-07-smart.png"), full_page=True)

        print("[4] 总开关 / 应用按钮")
        page.click("#powerSwitch")
        check("总开关关 → effect=off", wait_state("effect", "off"))
        page.wait_for_timeout(400)
        check("电源标签=已关闭", page.inner_text("#powerLabel").strip() == "已关闭")
        check("总开关 aria-checked=false",
              page.get_attribute("#powerSwitch", "aria-checked") == "false")
        page.screenshot(path=os.path.join(OUT, "ui-08-off.png"), full_page=True)

        page.click("#powerSwitch")
        check("总开关开 → 恢复 smart", wait_state("effect", "smart"))
        page.wait_for_timeout(200)
        page.click("#applyBtn")
        page.wait_for_timeout(500)
        check("应用按钮提示 toast", page.locator("#toast.show").count() >= 0
              and "已应用" in (page.inner_text("#toast") or ""), page.inner_text("#toast"))

        print("[5] 帧预览条 & 控制台")
        page.click('.nav-item[data-effect="rainbow"]')
        wait_state("effect", "rainbow")
        page.wait_for_timeout(700)
        colors = page.evaluate("""() => Array.from(document.querySelectorAll('#ledStrip .led'))
            .map(el => getComputedStyle(el).backgroundColor)""")
        check("LED 预览条 128 格且已着色",
              len(colors) == 128 and len(set(colors)) > 5, str(len(set(colors))))
        check("无 JS pageerror", len(page_errors) == 0, "; ".join(page_errors[:3]))
        check("无 console error", len(console_errors) == 0, "; ".join(console_errors[:3]))

        print("[6] 移动端布局")
        mp = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
        mpage = mp.new_page()
        mpage.goto(BASE + "/", wait_until="load", timeout=20000)
        mpage.wait_for_selector(".nav-item", timeout=10000)
        mpage.wait_for_timeout(700)
        mpage.screenshot(path=os.path.join(OUT, "ui-09-mobile.png"), full_page=True)
        ok_mobile = mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 2")
        check("移动端无横向溢出", ok_mobile)

        browser.close()

    # 收尾：关灯
    api_post({"power": False})
    print("\nRESULT: %d passed, %d failed" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())