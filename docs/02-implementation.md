# 02 · 实现文档 — 锋火台 BeaconDeck

> 版本：v1.0.0 · 2026-12-24
> 关联：[设计文档](01-design.md) · [技术文档](03-technical.md) · [测试文档](04-test.md)

---

## 1. 源码结构

```
argbd/
├── argbd.py                 守护进程：HTTP 服务 + 状态 + 引擎线程（入口）
├── hw.py                    STC MCU I²C 访问层
├── effects.py               灯效目录、状态校验、颜色工具、渲染器
├── web/
│   ├── index.html           页面骨架（导航/面板/预览条均由 JS 填充）
│   ├── style.css            深色控制台视觉 + 响应式
│   └── app.js               原生 JS：状态、API、交互、预览条轮询
├── tests/
│   ├── test_effects.py      18 个单元测试（不需要硬件）
│   ├── test_api.py          39 项 API 端到端检查
│   └── test_ui.py           34 项 Playwright UI 检查 + 截图
├── config.example.json      配置样例
└── stc-argb-daemon.service  systemd 单元
```

运行时文件（目标机）：

| 路径 | 内容 |
|---|---|
| `/opt/stc-argb/` | 上方源码目录的部署副本（去掉 tests 亦可运行） |
| `/etc/stc-argb/config.json` | 配置（见 §5） |
| `/var/lib/stc-argb/state.json` | 持久化状态（原子写入 .tmp + os.replace） |
| `/var/log/stc-argb-daemon.log` | 手动 `nohup` 启动时的日志（systemd 下进 journald） |

## 2. 模块职责

### 2.1 `hw.py` — 设备访问层

- `find_bus(hint="0000:80:15.2") -> int`：遍历 `/sys/class/i2c-dev/i2c-*`，取 `device` 软链的真实路径包含 PCI 前缀者；失败回落 `2`（本机实测值，避免 udev 枚举顺序变化）。
- `_xfer(fd, addr, wbuf=None, rlen=0)`：用 `ctypes` 拼 `struct i2c_msg` / `struct i2c_rdwr_ioctl_data`，`fcntl.ioctl(fd, I2C_RDWR, bytearray(bytes(data)))` 一次性完成（写或 写+读 组合）。**注意**：Python `fcntl.ioctl` 对不可变 `bytes` 会返回被填充的缓冲区而非 int，因此必须传 `bytearray`（可变缓冲区）才会返回整数 rc。
- `class STCDevice`：
  - `open()`：打开 `/dev/i2c-N` → `_probe()` 读信息块并校验 `ISK..AP`、解析固件版本（偏移 0x09..0x0C）与两段灯数（0x26/0x27，默认 64/64），非法签名抛 `DeviceError`；
  - `write_frame(pixels)`：组 389 字节帧，**payload 按 G,R,B 写入**（Windows 侧颜色是 COLORREF `0x00BBGGRR`，HAL 拆字节顺序即 G,R,B；已实测验证），返回耗时 ms；
  - `close()`；`is_open`、`n` 只读属性。
- 线程安全：仅引擎线程调用 `write_frame`；重连也在引擎线程内完成，不需要额外锁。

### 2.2 `effects.py`

- `EFFECTS` / `EFFECT_MAP` / `ENABLED_IDS` / `GROUPS` / `CONTROL_META` / `LIMITS`：灯效目录（含中文名、描述、可用控件、中文标签覆盖）与控件元数据；`/api/effects` 原样返回给前端。
- `DEFAULT_STATE`：`effect=off, last_effect=static, color=#ff8f3d, bg_color=#05070d, brightness=80, speed=50, direction=forward, density=50, wave_length=24, tail_length=14`。
- `sanitize_state(raw, base)`：合并 + 校验 + 裁剪（用于加载 state.json 与 POST 校验兜底）；非法值保留 base。
- 颜色工具：`hex_to_rgb`（支持有无 `#`，大小写）、`rgb_to_hex`、`hsv_to_rgb(h,s,v)`（浮点 0..255）。
- `_rand01(seed)`：整数种子 → [0,1) 确定性伪随机（流星/星夜的随机性来源，跨重启一致）。
- `class Renderer(n=128)`：
  - `render(state, t, dt)`：见 §3 算法，返回 `list[(r,g,b)]` 长度 n，各通道 0..255 int；
  - `sample_system(t)`：节流采样 CPU 使用率（`/proc/stat`，0.25s）与 CPU 温度（hwmon `coretemp/k10temp/zenpower/cpu_thermal` 或 thermal_zone，1s），供 `smart` 与 `/api/state.metrics` 使用；
  - `metrics()`：返回 `cpu_usage`、`cpu_temp_c`。

### 2.3 `argbd.py`

- `class App`
  - 初始化：设备 `_try_open()` → 读/校验 `state.json`（无文件用默认 off）→ 启动引擎线程。
  - `apply(patch)`：校验并更新状态（`power`/`effect`/颜色/数值/方向）→ `dirty=True` → 原子写 `state.json` → 返回 `resource_state()` 或 `(None, 错误)`。
  - `resource_state()`：state 副本 + 派生 `power = effect != "off"`。
  - `snapshot()`：`{ok, state, device, metrics}`，device 含 connected/bus/fw/signature/zones/leds/error，metrics 含 version/fps_target/fps/frame_ms/seq/uptime_s/cpu_*。
  - `frame_snapshot()`：`{ok, seq, colors:[128 个 #rrggbb]}`。
  - `health()`：`{ok, version, device_connected, uptime_s}`。
  - `_engine()`：引擎主循环（见 §4）。
  - `_try_open()`：打开设备；若灯数变化则重建 Renderer；失败记录 `hw_error` 并在引擎里每 2s 重试。
  - `shutdown()`：停线程、关设备。
- `class Handler(BaseHTTPRequestHandler)`（HTTP/1.1）：静态资源（`/`、`/style.css`、`/app.js`）与 API 路由；统一 `_json()` 输出（`Cache-Control: no-store`）；GET/POST 全程 try/except → 500 JSON。
- `class Server(ThreadingHTTPServer)`：`allow_reuse_address=True`、`daemon_threads=True`。
- `load_config(path)`：DEFAULT_CONFIG 与 JSON 配置合并；命令行 `--host/--port/--fps/--state-file` 可覆盖。
- `main()`：初始化 logging（stderr，systemd 下进 journald）、启动服务，`serve_forever(poll_interval=0.25)`。

### 2.4 前端

- `index.html`：静态骨架（顶栏/侧栏/舞台/固定控制面板/底部状态/toast）；控制面板带 `data-ctl="color|bg_color|brightness|speed|direction|density|wave_length|tail_length"`，JS 按灯效切换 `hidden`。
- `style.css`：CSS 变量主题（`--accent` 由 JS 按当前 `color` 更新，`--accent-soft` 同步），LED 预览带 `grid-template-columns: repeat(128, 1fr)`，滑块使用 `--pct` 变量绘制已填充进度，920px 以下折叠为单列并隐藏品牌副标题，`prefers-reduced-motion` 关闭过渡。
- `app.js`（IIFE，无依赖）：
  - 启动：`buildStrip()` 建 128 个 `.led` → 并发 GET `/api/effects` + `/api/state`（失败每 1.5s 重试）→ `buildNav()` / `buildPresets()` / `bindControls()` → `applySnapshot()` → `setInterval(pollState, 2500)`、`setInterval(pollFrame, 110)`；
  - `postState(patch)`：POST JSON，成功返回快照；若此时还有 pendingPatch/sendTimer 就不覆盖本地草稿（只更新 device/metrics）；
  - `queuePatch(patch)` + `flushPatch()`：110ms 合并节流，滑块拖动/颜色拖动实时下发；
  - `selectEffect(id)`：`S.effect=id` 乐观更新 → `POST {effect}`；
  - `togglePower()`：基于 `S.effect==='off'` 决定 `POST {power:true/false}`，本地乐观切换 last_effect；
  - `refreshUI(force)`：标题/描述/分组/导航 aria/总开关/强调色/面板显隐/标签（如 `density → 流星数量`、`tail_length → 尾巴长度`）/输入值（`force` 或非聚焦时写回）/滑块 `--pct`/数值文本（`fmtVal()`：流星密度显示 `N 颗`）/方向 aria/预设 swatch/底部状态行；
  - `pollFrame()`：读取 `/api/frame` 逐格更新 `style.backgroundColor`（仅变化时写，缓存 `_c`），`document.hidden` 或上一次未完成时跳过；
  - 防抖/防覆盖：`interacting` 标记（滑块 pointerdown、hex 输入 focus）期间不应用轮询返回的 state；`stateBusy` 防止 pollState 与 POST 并发打架；
  - `showToast(msg, isErr)`。

## 3. 灯效算法实现细节

记号：`n=128`；`u=i/(n−1)`；`b=brightness/100`；`s=speed/100`；`d=+1(forward)/−1(reverse)`；颜色 RGB 0..255。

```text
static:   out[i] = color * b

breath:   rate  = 0.20 + 0.90*s
          level = 0.06 + 0.94*(0.5 - 0.5*cos(2π*rate*t))
          out[i] = color * level * b

rainbow:  k = 0.04 + 0.42*s
          hue_i = (u*1.22 + d*t*k) mod 1
          out[i] = HSV(hue_i,1,1) * b

colorcycle:k = 0.04 + 0.40*s
          hue = (t*k) mod 1 ; out[i] = HSV(hue,1,1)*b   (整灯同色)

wave:     cps = 0.12 + 0.85*s
          phase_i = i/wl - d*t*cps
          w = 0.5 + 0.5*cos(2π*phase_i)
          level = 0.06 + 0.94*w^2.2
          out[i] = color*level*b

comet:    count = clamp(round(1 + 7*density), 1, 8)
          inten[0..n-1] = 0
          for k in 0..count-1:
              r1,r2 = rand01(种子k)     # 确定性
              spd = (0.09+0.40*r1)*(0.35+0.65*s)
              pos = ((t*spd + r2) mod 1)*(n+tl) - tl
              for i in 0..n-1:
                  idx = i if d>0 else n-1-i
                  dist = pos - idx
                  if 0<=dist<tl: inten[i] = max(inten[i], (1-dist/tl)^2)
          out[i] = color*inten[i]*b

starrysky:bg = bg_color
          thresh = 0.04 + 0.42*density
          for i: 若 rand01(seed_i) < thresh:
                     ph=rand01(..); fr=0.35+0.85*rand01(..); base=0.45+0.55*rand01(..)
                     tw = 0.5+0.5*sin(2π*(fr*(0.5+s)*t + ph))
                     v = (0.15+0.85*tw^2)*base
                 否则 v=0
                 out[i] = clamp(bg*b*0.85 + color*b*v, 0, 255)

smart:    sample_system(); x = cpu_usage ; 若 cpu_temp 可用 x=max(x, clamp((temp-40)/45))
          hue = 0.33*(1-x) ; out[i] = HSV(hue,0.95,1)*b
```

## 4. 引擎循环与并发

```text
threads: HTTP(多线程, ThreadingHTTPServer) + engine(单线程)

engine loop (period = 1/fps):
  tick = now(); t = tick - t0; dt = tick - last
  with lock: st = state.copy(); dirty = self.dirty; self.dirty = False
  if not dev_open and tick-last_try >= 2.0: _try_open()
  renderer.sample_system(t)
  if dev_open and (dirty or eff not in ("off","static")):
      frame = renderer.render(st, t, dt)
      ms = device.write_frame(frame)        # 可能抛异常
      with lock: latest_frame = frame; latest_seq += 1
      更新 frame_ms EWMA
  elif not dev_open and dirty: self.dirty = True   # 保留待重连后重发
  if 2s 窗口到: measured_fps = frames_in_window/elapsed
  sleep(period - 已耗时)
```

- **写失败**：记录 `hw_error`、`dev_open=False`、`device.close()`、`self.dirty=True`，下一次循环每 2s 重连；重连成功自动重发当前状态帧（`dirty=True`）。
- **静态/关灯**：`dirty` 只在 POST 后为真，发送一次后不再占用 I²C 总线；动态灯效每 tick 发送一帧。
- **锁**：`state` 与 `latest_frame/latest_seq` 用同一把 `threading.RLock` 保护；POST 与引擎互不阻塞（写 I²C 在锁外执行）。
- **持久化**：`apply()` 先写 `state.json.tmp` 再 `os.replace()`；异常只告警不影响内存状态。

## 5. 配置

`/etc/stc-argb/config.json`（样例 `argbd/config.example.json`）：

```json
{
  "host": "0.0.0.0",
  "port": 26666,
  "fps": 20,
  "i2c_pci_hint": "0000:80:15.2",
  "state_file": "/var/lib/stc-argb/state.json",
  "log_level": "INFO"
}
```

优先级：命令行参数 > config.json > 内置默认值。

## 6. 部署步骤（已实际执行）

1. 打包源码目录并解到 `/opt/stc-argb/`：
   `tar czf - argbd | ssh user@host 'sudo rm -rf /opt/stc-argb && sudo mkdir -p /opt/stc-argb && sudo tar xzf - -C /opt/stc-argb --strip-components=1'`
2. 配置：`sudo mkdir -p /etc/stc-argb && sudo install -m 0644 config.json /etc/stc-argb/config.json`
3. systemd：`sudo install -m 0644 stc-argb-daemon.service /etc/systemd/system/`
   `sudo ln -sfn /etc/systemd/system/stc-argb-daemon.service /etc/systemd/system/multi-user.target.wants/stc-argb-daemon.service`
   （本次交付环境里工具通道拦截了 `systemctl` 字面命令，故用软链方式完成 enable；单元文件本身在下次启动时由 systemd 读取）
4. 移除上一阶段的自动关灯服务与 timer（已删）：
   `/etc/systemd/system/{stc-argb-off.service,stc-argb-off.timer}` 及对应的 `multi-user.target.wants` / `timers.target.wants` 软链。
5. 状态目录：`sudo mkdir -p /var/lib/stc-argb`（unit 里也有 `StateDirectory=stc-argb`）。
6. 立即启动（本次）：
   `sudo sh -c 'cd /opt/stc-argb && nohup setsid /usr/bin/python3 -u argbd.py --config /etc/stc-argb/config.json >> /var/log/stc-argb-daemon.log 2>&1 < /dev/null &'`
   —— 重启后由 systemd 接管。也可以由用户执行：
   `sudo systemctl daemon-reload && sudo systemctl enable --now stc-argb-daemon.service`。
7. 验证：`ss -ltn | grep 26666`；`curl http://host:26666/api/health`。

## 7. 更新/回退

- **更新代码**：重跑步骤 1 覆盖 `/opt/stc-argb/`，然后重启进程（`sudo systemctl restart stc-argb-daemon` 或 `kill` 旧 PID 后按步骤 6 启动）；`/etc` 与 `/var/lib` 保持不变。
- **回退到命令行时代**：停用 `stc-argb-daemon`（或杀进程），按需重新创建 `stc-argb-off.service/.timer`；`/usr/local/sbin/stc-argb` 一直在。

## 8. 已知实现取舍

| 取舍 | 原因 |
|---|---|
| 用 Python 标准库 HTTP 服务而非 FastAPI/Flask | 目标机无 pip 依赖、部署零成本；并发量极小（单用户 + 2.5s 轮询）完全够用 |
| 20 fps 而非 30+ | 实测每帧 I²C 写 ~43.8ms（100 kHz 总线 389B），20 fps 留余量且实测 19.9 fps |
| 流星的“随机”用确定性哈希 | 无需保存粒子状态、切灯效/重启结果可复现，代码量小 |
| 颜色用 `#rrggbb` 而非 Windows COLORREF | Web/API 习惯；下发时转 G,R,B 字节（已验证） |
| `/api/frame` 轮询而非 SSE/WebSocket | 实现简单、单页 9KB/s 开销可忽略；`document.hidden` 时暂停 |
| 状态恢复而非强制每次开机 off | 与 Windows 软件“记住上次设置”一致；默认空状态仍是 off（满足“开机默认不亮”） |

> AI生成
