"""effects.py - effect catalogue, colour helpers and the software renderer.

The STC MCU has no built-in effect engine: the Windows software (MAXSUN
Sync 2) renders every effect in user space and streams 128 LED colours as
one SetEffect frame.  This module does the same in Python.

Frame rate budget: one SetEffect frame is 389 bytes on a 100 kHz I2C bus
(~40 ms measured), so the default tick is 20 fps (50 ms).  Animations are
all deterministic functions of wall-clock *t* (seconds) - no per-effect
state has to be kept except for the CPU usage/temperature sampler used by
the "smart" effect.
"""
from __future__ import annotations

import glob
import math
import os
import time

# ---------------------------------------------------------------------------
# catalogue (descriptions copied from MAXSUN Sync 2's Chinese resource pack)
# ---------------------------------------------------------------------------
EFFECTS = [
    {
        "id": "off", "name": "关灯", "group": "basic",
        "desc": "关闭灯光，停止当前效果。", "controls": [],
    },
    {
        "id": "static", "name": "单色", "group": "basic",
        "desc": "单一色常亮，支持全色系自定义，适合桌搭与静态美学。",
        "controls": ["color", "brightness"],
    },
    {
        "id": "breath", "name": "呼吸", "group": "basic",
        "desc": "单一色渐变明暗交替模拟呼吸节奏，可调闪烁频率。",
        "controls": ["color", "brightness", "speed"],
    },
    {
        "id": "colorcycle", "name": "循环", "group": "fancy",
        "desc": "多色自动切换，速度可调，营造活跃动态氛围。",
        "controls": ["brightness", "speed"],
    },
    {
        "id": "rainbow", "name": "彩虹", "group": "fancy",
        "desc": "动态彩虹色流效果，呈流水状过渡。",
        "controls": ["brightness", "speed", "direction"],
    },
    {
        "id": "wave", "name": "波浪", "group": "fancy",
        "desc": "模拟海浪一样一波一波的划过，可调节速度和波浪大小。",
        "controls": ["color", "brightness", "speed", "direction", "wave_length"],
    },
    {
        "id": "comet", "name": "流星", "group": "fancy",
        "desc": "模拟流星随机划过，可调节流星数量与速度。",
        "controls": ["color", "brightness", "speed", "direction",
                     "density", "tail_length"],
        "labels": {"density": "流星数量", "tail_length": "尾巴长度"},
    },
    {
        "id": "starrysky", "name": "星夜", "group": "fancy",
        "desc": "模拟星空闪烁，支持星空底色和星星密度、颜色调节。",
        "controls": ["color", "bg_color", "brightness", "speed", "density"],
        "labels": {"density": "星星密度"},
    },
    {
        "id": "smart", "name": "智能", "group": "fancy",
        "desc": "实时关联 CPU 温度 / 使用率触发颜色梯度变化。",
        "controls": ["brightness"],
    },
    {
        "id": "audio", "name": "音乐", "group": "more", "disabled": True,
        "desc": "解析音频数据，灯光随音量 / 节奏变化（本版本暂未开放）。",
        "controls": [],
    },
    {
        "id": "input", "name": "键闪", "group": "more", "disabled": True,
        "desc": "点击键鼠触发亮灯，随操作频率形成节奏光效（本版本暂未开放）。",
        "controls": [],
    },
]
EFFECT_MAP = {e["id"]: e for e in EFFECTS}
ENABLED_IDS = tuple(e["id"] for e in EFFECTS if not e.get("disabled"))

GROUPS = [
    {"id": "basic", "name": "基础灯效"},
    {"id": "fancy", "name": "炫彩灯效"},
    {"id": "more", "name": "更多"},
]

# slider ranges (the frontend also reads these from /api/effects)
LIMITS = {
    "brightness": (0, 100, 1),
    "speed": (0, 100, 1),
    "density": (0, 100, 1),
    "wave_length": (8, 64, 1),   # LEDs per wave
    "tail_length": (2, 64, 1),   # LEDs behind a meteor head
}

CONTROL_META = {
    "color": {"label": "颜色", "kind": "color"},
    "bg_color": {"label": "背景颜色", "kind": "color"},
    "brightness": {"label": "灯光亮度", "kind": "range", "min": 0, "max": 100, "unit": "%"},
    "speed": {"label": "速度调节", "kind": "range", "min": 0, "max": 100, "unit": "%"},
    "direction": {"label": "方向", "kind": "direction",
                  "options": [["forward", "正向"], ["reverse", "反向"]]},
    "density": {"label": "密度", "kind": "range", "min": 0, "max": 100, "unit": "%"},
    "wave_length": {"label": "波浪长度", "kind": "range", "min": 8, "max": 64, "unit": " LED"},
    "tail_length": {"label": "尾巴长度", "kind": "range", "min": 2, "max": 64, "unit": " LED"},
}

DEFAULT_STATE = {
    "effect": "off",
    "last_effect": "static",
    "color": "#ff8f3d",
    "bg_color": "#05070d",
    "brightness": 80,
    "speed": 50,
    "direction": "forward",
    "density": 50,
    "wave_length": 24,
    "tail_length": 14,
}

_HEX = set("0123456789abcdefABCDEF")


# ---------------------------------------------------------------------------
# colour helpers
# ---------------------------------------------------------------------------
def hex_to_rgb(value):
    """'#rrggbb' / 'rrggbb' -> (r, g, b) ints, or None when malformed."""
    if not isinstance(value, str):
        return None
    s = value.strip()
    if s.startswith("#"):
        s = s[1:]
    if len(s) != 6 or any(ch not in _HEX for ch in s):
        return None
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def rgb_to_hex(rgb) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    return "#%02x%02x%02x" % (r, g, b)


def hsv_to_rgb(h: float, s: float = 1.0, v: float = 1.0):
    """h in [0,1), s/v in [0,1]; returns floats 0..255."""
    h = h % 1.0
    i = int(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    i %= 6
    if i == 0:
        r, g, b = v, t, p
    elif i == 1:
        r, g, b = q, v, p
    elif i == 2:
        r, g, b = p, v, t
    elif i == 3:
        r, g, b = p, q, v
    elif i == 4:
        r, g, b = t, p, v
    else:
        r, g, b = v, p, q
    return (r * 255.0, g * 255.0, b * 255.0)


def _rand01(seed: int) -> float:
    """Deterministic pseudo-random in [0,1) from an integer seed."""
    x = (seed * 2654435761 + 0x9E3779B9) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 2246822519) & 0xFFFFFFFF
    x ^= x >> 13
    x = (x * 3266489917) & 0xFFFFFFFF
    x ^= x >> 16
    return x / 4294967296.0


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# ---------------------------------------------------------------------------
# state validation
# ---------------------------------------------------------------------------
def sanitize_state(raw: dict, base: dict | None = None) -> dict:
    """Merge *raw* over *base* (defaults) and validate / clamp every field."""
    st = dict(DEFAULT_STATE if base is None else base)
    if not isinstance(raw, dict):
        return st
    if "effect" in raw:
        e = raw["effect"]
        if isinstance(e, str) and e in EFFECT_MAP and not EFFECT_MAP[e].get("disabled"):
            st["effect"] = e
    if "last_effect" in raw:
        e = raw["last_effect"]
        if isinstance(e, str) and e in EFFECT_MAP and e != "off" \
                and not EFFECT_MAP[e].get("disabled"):
            st["last_effect"] = e
    for key in ("color", "bg_color"):
        if key in raw:
            rgb = hex_to_rgb(raw[key])
            if rgb is not None:
                st[key] = rgb_to_hex(rgb)
    for key in ("brightness", "speed", "density", "wave_length", "tail_length"):
        if key in raw and isinstance(raw[key], (int, float)) and not isinstance(raw[key], bool):
            lo, hi, _step = LIMITS[key]
            st[key] = int(round(_clamp(float(raw[key]), lo, hi)))
    if raw.get("direction") in ("forward", "reverse"):
        st["direction"] = raw["direction"]
    if st.get("effect") == "off" and st.get("last_effect") == "off":
        st["last_effect"] = "static"
    return st


# ---------------------------------------------------------------------------
# renderer
# ---------------------------------------------------------------------------
class Renderer:
    """Computes one frame (list of (r,g,b) ints) for a given state and time."""

    def __init__(self, n: int = 128):
        self.n = n
        self._cpu_prev = None       # (total, idle)
        self._cpu_usage = 0.0
        self._cpu_sample_t = -99.0
        self._temp_c = None
        self._temp_t = -99.0
        self._temp_path = None
        self._temp_checked = False

    # -- system monitors (for the "smart" effect) ------------------------
    def sample_system(self, now: float) -> None:
        if now - self._cpu_sample_t >= 0.25:
            try:
                with open("/proc/stat", "r", encoding="ascii") as fh:
                    parts = fh.readline().split()
                values = [int(x) for x in parts[1:9]]
                idle = values[3] + values[4]
                total = sum(values)
                if self._cpu_prev is not None:
                    d_total = total - self._cpu_prev[0]
                    d_idle = idle - self._cpu_prev[1]
                    if d_total > 0:
                        self._cpu_usage = _clamp(1.0 - d_idle / d_total, 0.0, 1.0)
                self._cpu_prev = (total, idle)
            except Exception:
                pass
            self._cpu_sample_t = now
        if now - self._temp_t >= 1.0:
            self._temp_t = now
            if not self._temp_checked:
                self._temp_checked = True
                self._temp_path = self._find_temp_path()
            if self._temp_path:
                try:
                    with open(self._temp_path, "r", encoding="ascii") as fh:
                        self._temp_c = int(fh.read().strip()) / 1000.0
                except Exception:
                    self._temp_c = None

    @staticmethod
    def _find_temp_path():
        try:
            for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
                try:
                    name = open(os.path.join(hw, "name")).read().strip().lower()
                except OSError:
                    continue
                if name in ("coretemp", "k10temp", "zenpower", "cpu_thermal"):
                    p = os.path.join(hw, "temp1_input")
                    if os.path.exists(p):
                        return p
            for tz in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
                try:
                    typ = open(os.path.join(tz, "type")).read().strip().lower()
                    p = os.path.join(tz, "temp")
                    if "x86_pkg" in typ or "cpu" in typ or "soc" in typ:
                        if os.path.exists(p):
                            return p
                except OSError:
                    continue
        except Exception:
            pass
        return None

    def metrics(self) -> dict:
        return {
            "cpu_usage": round(self._cpu_usage * 100.0, 1),
            "cpu_temp_c": None if self._temp_c is None else round(self._temp_c, 1),
        }

    # -- main entry ------------------------------------------------------
    def render(self, st: dict, t: float, dt: float = 0.0):
        eff = st.get("effect", "off")
        n = self.n
        if eff == "off":
            return [(0, 0, 0)] * n

        b = _clamp(st.get("brightness", 80) / 100.0, 0.0, 1.0)
        color = hex_to_rgb(st.get("color", "#ffffff")) or (255, 255, 255)
        speed = _clamp(st.get("speed", 50) / 100.0, 0.0, 1.0)
        dirsign = -1.0 if st.get("direction") == "reverse" else 1.0
        density = _clamp(st.get("density", 50) / 100.0, 0.0, 1.0)
        wl = max(1, int(st.get("wave_length", 24)))
        tl = max(1, int(st.get("tail_length", 14)))

        if eff == "static":
            return [(int(color[0] * b), int(color[1] * b), int(color[2] * b))] * n

        if eff == "breath":
            rate = 0.20 + 0.90 * speed              # Hz
            level = 0.06 + 0.94 * (0.5 - 0.5 * math.cos(2.0 * math.pi * rate * t))
            k = level * b
            return [(int(color[0] * k), int(color[1] * k), int(color[2] * k))] * n

        if eff == "rainbow":
            k = 0.04 + 0.42 * speed
            out = []
            for i in range(n):
                u = i / (n - 1) if n > 1 else 0.0
                hue = (u * 1.22 + dirsign * t * k) % 1.0
                r, g, bl = hsv_to_rgb(hue, 1.0, 1.0)
                out.append((int(r * b), int(g * b), int(bl * b)))
            return out

        if eff == "colorcycle":
            k = 0.04 + 0.40 * speed
            hue = (t * k) % 1.0
            r, g, bl = hsv_to_rgb(hue, 1.0, 1.0)
            return [(int(r * b), int(g * b), int(bl * b))] * n

        if eff == "wave":
            cps = 0.12 + 0.85 * speed
            out = []
            for i in range(n):
                phase = (i / wl) - dirsign * t * cps
                w = 0.5 + 0.5 * math.cos(2.0 * math.pi * phase)
                level = 0.06 + 0.94 * (w ** 2.2)
                k = level * b
                out.append((int(color[0] * k), int(color[1] * k), int(color[2] * k)))
            return out

        if eff == "comet":
            count = max(1, min(8, int(1 + density * 7 + 0.5)))
            inten = [0.0] * n
            for k in range(count):
                r1 = _rand01(k * 97 + 1)
                r2 = _rand01(k * 197 + 2)
                spd = (0.09 + 0.40 * r1) * (0.35 + 0.65 * speed)
                phase = (t * spd + r2) % 1.0
                pos = phase * (n + tl) - tl          # head position in LED units
                for i in range(n):
                    idx = i if dirsign > 0 else (n - 1 - i)
                    d = pos - idx
                    if 0.0 <= d < tl:
                        f = (1.0 - d / tl) ** 2.0
                        if f > inten[i]:
                            inten[i] = f
            return [(int(color[0] * inten[i] * b),
                     int(color[1] * inten[i] * b),
                     int(color[2] * inten[i] * b)) for i in range(n)]

        if eff == "starrysky":
            bg = hex_to_rgb(st.get("bg_color", "#05070d")) or (0, 0, 0)
            out = []
            thresh = 0.04 + density * 0.42
            for i in range(n):
                if _rand01(i * 131 + 7) < thresh:
                    ph = _rand01(i * 257 + 3)
                    fr = 0.35 + 0.85 * _rand01(i * 331 + 9)
                    tw = 0.5 + 0.5 * math.sin(
                        2.0 * math.pi * (fr * (0.5 + speed) * t + ph))
                    base = 0.45 + 0.55 * _rand01(i * 401 + 5)
                    v = (0.15 + 0.85 * (tw ** 2.0)) * base
                else:
                    v = 0.0
                r = bg[0] * b * 0.85 + color[0] * b * v
                g = bg[1] * b * 0.85 + color[1] * b * v
                bl = bg[2] * b * 0.85 + color[2] * b * v
                out.append((min(255, int(r)), min(255, int(g)), min(255, int(bl))))
            return out

        if eff == "smart":
            self.sample_system(t)
            x = self._cpu_usage
            if self._temp_c is not None:
                xt = _clamp((self._temp_c - 40.0) / 45.0, 0.0, 1.0)
                x = max(x, xt)
            hue = 0.33 * (1.0 - x)                   # green -> yellow -> red
            r, g, bl = hsv_to_rgb(hue, 0.95, 1.0)
            return [(int(r * b), int(g * b), int(bl * b))] * n

        # unknown / disabled effect: do not write anything visible
        return [(0, 0, 0)] * n