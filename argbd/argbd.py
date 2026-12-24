#!/usr/bin/env python3
"""argbd.py - STC ARGB web control daemon (default HTTP :26666).

Architecture
------------
  * HTTP thread (ThreadingHTTPServer): serves the web UI + JSON API
  * Engine thread: ticks at ``fps`` (default 20), renders the selected
    effect with effects.Renderer and pushes one SetEffect frame over I2C.
  * State: dict shared under a lock, persisted to /var/lib/stc-argb/state.json.

API
---
  GET  /api/state    -> state + device + metrics
  POST /api/state    -> partial update, returns snapshot
  GET  /api/effects  -> effect catalogue / control metadata
  GET  /api/frame    -> last rendered frame (128 hex colours, for the UI strip)
  GET  /api/health   -> liveness probe
  GET  /             -> web UI
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import effects  # noqa: E402
import hw  # noqa: E402

log = logging.getLogger("argbd")
WEB_DIR = os.path.join(HERE, "web")
VERSION = "1.0.0"

DEFAULT_CONFIG = {
    "host": "0.0.0.0",
    "port": 26666,
    "fps": 20.0,
    "i2c_pci_hint": hw.DEFAULT_HINT,
    "state_file": "/var/lib/stc-argb/state.json",
    "log_level": "INFO",
}


class App:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.state_file = cfg.get("state_file", DEFAULT_CONFIG["state_file"])
        self.fps = float(cfg.get("fps", 20.0))
        if self.fps <= 0:
            self.fps = 20.0

        self.device = hw.STCDevice(cfg.get("i2c_pci_hint", hw.DEFAULT_HINT))
        self.dev_open = False
        self.hw_error = None
        self.bus = None
        self.fw = ""
        self.n1 = 64
        self.n2 = 64

        self.renderer = effects.Renderer(128)
        self.dirty = True
        self._open_t = 0.0
        self.latest_frame = [(0, 0, 0)] * 128
        self.latest_seq = 0
        self.frame_ms = 0.0
        self.measured_fps = 0.0
        self.started = time.monotonic()

        self._try_open()
        self.state = self._load_state()
        self.running = True
        self.thread = threading.Thread(target=self._engine, name="engine", daemon=True)
        self.thread.start()
        log.info("argbd %s started: state effect=%s, fps=%.1f",
                 VERSION, self.state["effect"], self.fps)

    # -- device ----------------------------------------------------------
    def _try_open(self) -> bool:
        try:
            self.device.open()
            self.dev_open = True
            self.bus = self.device.bus
            self.fw = self.device.fw
            self.n1, self.n2 = self.device.n1, self.device.n2
            self.hw_error = None
            if self.renderer.n != self.device.n:
                self.renderer = effects.Renderer(self.device.n)
            self.dirty = True
            log.info("STC MCU on i2c-%s fw=%s zones=%d+%d",
                     self.bus, self.fw, self.n1, self.n2)
            return True
        except Exception as exc:  # noqa: BLE001
            self.dev_open = False
            self.hw_error = str(exc)
            log.error("STC MCU open failed: %s", exc)
            return False

    # -- state persistence ----------------------------------------------
    def _load_state(self) -> dict:
        st = dict(effects.DEFAULT_STATE)
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                st = effects.sanitize_state(saved, st)
        except FileNotFoundError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.warning("cannot read state file %s: %s", self.state_file, exc)
        return st

    def _save_state(self) -> None:
        try:
            directory = os.path.dirname(self.state_file) or "."
            os.makedirs(directory, exist_ok=True)
            tmp = self.state_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.state, fh, ensure_ascii=False, indent=1)
            os.replace(tmp, self.state_file)
        except Exception as exc:  # noqa: BLE001
            log.warning("cannot write state file %s: %s", self.state_file, exc)

    # -- state mutation --------------------------------------------------
    def resource_state(self) -> dict:
        with self.lock:
            st = dict(self.state)
        st["power"] = st.get("effect") != "off"
        return st

    def apply(self, patch) -> tuple[dict | None, str | None]:
        if not isinstance(patch, dict):
            return None, "request body must be a JSON object"
        with self.lock:
            st = dict(self.state)
            if "power" in patch:
                v = patch["power"]
                if not isinstance(v, bool):
                    return None, "power must be true / false"
                if v:
                    if st.get("effect") == "off":
                        last = st.get("last_effect", "static")
                        if last not in effects.ENABLED_IDS or last == "off":
                            last = "static"
                        st["effect"] = last
                else:
                    if st.get("effect") != "off":
                        st["last_effect"] = st["effect"]
                    st["effect"] = "off"
            if "effect" in patch:
                e = patch["effect"]
                if not isinstance(e, str) or e not in effects.EFFECT_MAP:
                    return None, "unknown effect %r" % (e,)
                if effects.EFFECT_MAP[e].get("disabled"):
                    return None, "effect %r is not supported yet" % e
                if e == "off":
                    if st.get("effect") != "off":
                        st["last_effect"] = st["effect"]
                    st["effect"] = "off"
                else:
                    st["effect"] = e
            for key in ("color", "bg_color"):
                if key in patch:
                    rgb = effects.hex_to_rgb(patch[key])
                    if rgb is None:
                        return None, "%s must be #RRGGBB" % key
                    st[key] = effects.rgb_to_hex(rgb)
            for key in ("brightness", "speed", "density", "wave_length", "tail_length"):
                if key in patch:
                    v = patch[key]
                    if isinstance(v, bool) or not isinstance(v, (int, float)):
                        return None, "%s must be a number" % key
                    lo, hi, _ = effects.LIMITS[key]
                    st[key] = int(round(max(lo, min(hi, float(v)))))
            if "direction" in patch:
                v = patch["direction"]
                if v not in ("forward", "reverse"):
                    return None, "direction must be 'forward' or 'reverse'"
                st["direction"] = v
            # an effect other than "off" always implies power on
            if st.get("effect") != "off" and st.get("last_effect") == "off":
                st["last_effect"] = "static"
            self.state = effects.sanitize_state(st, st)
            self.dirty = True
            self._save_state()
            log.info("state -> effect=%s power=%s color=%s brightness=%s speed=%s",
                     self.state["effect"], self.state["effect"] != "off",
                     self.state["color"], self.state["brightness"], self.state["speed"])
            return self.resource_state(), None

    # -- snapshots -------------------------------------------------------
    def snapshot(self) -> dict:
        st = self.resource_state()
        return {
            "ok": True,
            "state": st,
            "device": {
                "connected": self.dev_open,
                "bus": ("i2c-%s" % self.bus) if self.bus is not None else None,
                "fw": self.fw or None,
                "signature": bool(self.device.signature),
                "zones": [self.n1, self.n2],
                "leds": self.n1 + self.n2,
                "error": self.hw_error,
            },
            "metrics": {
                "version": VERSION,
                "fps_target": self.fps,
                "fps": round(self.measured_fps, 1),
                "frame_ms": round(self.frame_ms, 1),
                "seq": self.latest_seq,
                "uptime_s": round(time.monotonic() - self.started, 1),
                **self.renderer.metrics(),
            },
        }

    def frame_snapshot(self) -> dict:
        with self.lock:
            frame = list(self.latest_frame)
            seq = self.latest_seq
        return {"ok": True, "seq": seq, "colors": [effects.rgb_to_hex(c) for c in frame]}

    def health(self) -> dict:
        return {
            "ok": True,
            "version": VERSION,
            "device_connected": self.dev_open,
            "uptime_s": round(time.monotonic() - self.started, 1),
        }

    # -- engine loop -----------------------------------------------------
    def _engine(self) -> None:
        period = 1.0 / self.fps
        t0 = time.monotonic()
        last = t0
        fps_t = t0
        frames_in_window = 0
        while self.running:
            tick = time.monotonic()
            trel = tick - t0
            dt = tick - last
            last = tick

            with self.lock:
                st = dict(self.state)
                dirty = self.dirty
                self.dirty = False

            if not self.dev_open and tick - self._open_t >= 2.0:
                self._open_t = tick
                self._try_open()

            eff = st.get("effect", "off")
            animated = eff not in ("off", "static")
            self.renderer.sample_system(trel)

            if self.dev_open and (dirty or animated):
                try:
                    frame = self.renderer.render(st, trel, dt)
                    ms = self.device.write_frame(frame)
                    self.frame_ms = ms if self.frame_ms == 0 else self.frame_ms * 0.8 + ms * 0.2
                    with self.lock:
                        self.latest_frame = frame
                        self.latest_seq += 1
                    frames_in_window += 1
                except Exception as exc:  # noqa: BLE001
                    log.error("I2C write failed: %s", exc)
                    self.hw_error = str(exc)
                    self.dev_open = False
                    self.device.close()
                    with self.lock:
                        self.dirty = True
            elif not self.dev_open and dirty:
                with self.lock:
                    self.dirty = True

            if tick - fps_t >= 2.0:
                elapsed = tick - fps_t
                self.measured_fps = frames_in_window / elapsed if elapsed > 0 else 0.0
                frames_in_window = 0
                fps_t = tick

            rest = period - (time.monotonic() - tick)
            if rest > 0:
                time.sleep(rest)

    def shutdown(self) -> None:
        self.running = False
        try:
            self.device.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    app: App = None  # type: ignore[assignment]
    server_version = "argbd/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path in ASSETS:
                name, ctype = ASSETS[path]
                with open(os.path.join(WEB_DIR, name), "rb") as fh:
                    self._send(200, fh.read(), ctype)
                return
            if path == "/api/state":
                self._json(200, self.app.snapshot())
                return
            if path == "/api/effects":
                self._json(200, {
                    "ok": True,
                    "groups": effects.GROUPS,
                    "effects": effects.EFFECTS,
                    "controls": effects.CONTROL_META,
                })
                return
            if path == "/api/frame":
                self._json(200, self.app.frame_snapshot())
                return
            if path == "/api/health":
                self._json(200, self.app.health())
                return
            if path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
                return
            self._json(404, {"ok": False, "error": "not found"})
        except Exception as exc:  # noqa: BLE001
            log.exception("GET %s failed", path)
            self._json(500, {"ok": False, "error": str(exc)})

    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        if path != "/api/state":
            self._json(404, {"ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0 or length > 32768:
                self._json(400, {"ok": False, "error": "invalid Content-Length"})
                return
            raw = self.rfile.read(length)
            try:
                patch = json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                self._json(400, {"ok": False, "error": "invalid JSON body"})
                return
            _st, err = self.app.apply(patch)
            if err:
                self._json(400, {"ok": False, "error": err})
                return
            self._json(200, self.app.snapshot())
        except Exception as exc:  # noqa: BLE001
            log.exception("POST %s failed", path)
            self._json(500, {"ok": False, "error": str(exc)})


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def load_config(path: str | None) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception as exc:  # noqa: BLE001
            print("argbd: cannot read config %s: %s" % (path, exc), file=sys.stderr)
    return cfg


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="STC ARGB web control daemon")
    ap.add_argument("--config", default="/etc/stc-argb/config.json")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--fps", type=float)
    ap.add_argument("--state-file")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.host:
        cfg["host"] = args.host
    if args.port:
        cfg["port"] = args.port
    if args.fps:
        cfg["fps"] = args.fps
    if args.state_file:
        cfg["state_file"] = args.state_file

    level = getattr(logging, str(cfg.get("log_level", "INFO")).upper(), logging.INFO)
    logging.basicConfig(level=level,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = App(cfg)
    Handler.app = app
    httpd = Server((cfg["host"], int(cfg["port"])), Handler)
    log.info("listening on http://%s:%s/", cfg["host"], cfg["port"])
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        app.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())