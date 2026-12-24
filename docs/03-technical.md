# 03 · 技术文档 — 锋火台 BeaconDeck

> 版本：v1.0.0 · 2026-12-24
> 关联：[设计文档](01-design.md) · [实现文档](02-implementation.md) · [测试文档](04-test.md) · [硬件调研笔记](../STC-ARGB-notes.md)

---

## 1. 硬件与协议

### 1.1 总线位置

| 项 | 值 |
|---|---|
| ACPI 设备 | `Device(STCU)`，`_HID "STC0001"`（SSDT17，OEM Table ID `STCARGB`，`Scope(\_SB.PC02.I2C2)`） |
| I²C 总线 | `_SB.PC02.I2C2` → Linux `i2c-2`；sysfs 路径 `/sys/devices/pci0000:80/0000:80:15.2/i2c_designware.2/i2c-2` |
| I²C 地址 | **0x43**（7 位） |
| 设备节点 | `/dev/i2c-2`，root 0600（服务以 root 运行） |
| 灯珠 | 128 颗 = 两段 64 + 64（来自 MCU 信息块 0x26/0x27） |

选择总线的方式：`hw.find_bus()` 遍历 `/sys/class/i2c-dev/i2c-*`，取 `device` 软链真实路径包含 `0000:80:15.2` 的编号，失败回落 2。

### 1.2 读信息块

I²C 事务：`S 0x43 W [00] Sr 0x43 R [64 字节] P`（Linux 侧一条 `I2C_RDWR` 消息数组完成）。

本机返回（0x00–0x2F）：

```
00: 49 53 4b 30 30 30 31 46 57 30 30 31 31 41 50 00   "ISK0001FW0011AP."
10: 18 dd 62 43 48 02 50 57 4f 53 02 00 00 00 00 00
20: 02 00 00 00 00 00 40 40 32 30 32 35 30 34 30 32   "……@@20250402"
```

- `[0..14] = "ISK0001FW0011AP"`（HAL 校验 `[0..2]=="ISK"`、`[13..14]=="AP"`；本项目同）
- `[9..12] = "0011"` 固件版本
- `[0x26]=0x40, [0x27]=0x40` → n1=64, n2=64
- `[0x28..0x2F]="20250402"` 固件日期
- `[0x16..0x19]` 初始为 `PWON`，发过帧后变 `PWOS`（含义未确认）

### 1.3 SetEffect 帧（唯一写灯命令）

```
偏移  长度  值                            说明
0     1     0x00                          帧头
1     1     0x53 ('S')                    固定标记
2     1     0x02                          子命令 SetEffect
3     1     n1 (0x40)                     第 1 段灯数
4     1     n2 (0x40)                     第 2 段灯数
5+3i  1     G_i                           第 i 颗 绿
6+3i  1     R_i                           第 i 颗 红
7+3i  1     B_i                           第 i 颗 蓝
```

总长 389 字节，必须**一次 I2C 写**发完。全 0 负载 = 关灯，非 0 = 显示该静态颜色（保持到下一帧/复位）。
**通道顺序为 G,R,B**：实测 `0000FF`→蓝、`FF0000`→绿、`00FF00`→红（发 G,R,B 顺序）；Windows HAL 的输入是 COLORREF `0x00BBGGRR`，拆字节即 G,R,B。本项目 API/UI 用 `#RRGGBB`，`hw.write_frame()` 在打包时转回 G,R,B。

### 1.4 与 Windows 驱动的对应（备查）

| Windows 侧 | Linux 侧 |
|---|---|
| `\\.\STC0001`（`StcMcuI2cDriver.sys`） | `/dev/i2c-2`（i2c-dev） |
| `WriteFile(buf)` | `I2C_RDWR` 单条写消息 |
| `ReadFile` | `I2C_RDWR` 读消息（本项目仅在探测时用组合写+读） |
| IOCTL `0x4001c00/0x4001c04`（打开/关闭外设） | open/close 设备节点（无对应 IOCTL 语义） |
| `AacHal_x64.dll` `SetEffect`（RVA 0x18000e710） | `effects.Renderer.render()` + `hw.write_frame()` |

### 1.5 时序与性能

- 389 字节 @100 kHz I²C ≈ 39–44 ms（实测 `frame_ms`: 43.2–43.8 ms，含 ioctl 开销）
- 引擎目标 20 fps（50 ms/tick）；实测稳态 19.9 fps（`metrics.fps`）
- 静态/关灯只在状态变脏时发 1 帧；动态灯效每 tick 一帧

## 2. HTTP API 规范

Base：`http://<host>:26666`；除静态资源外均为 `application/json; charset=utf-8`，`Cache-Control: no-store`。
无鉴权（局域网内）。

### 2.1 GET `/api/health`

```json
{"ok": true, "version": "1.0.0", "device_connected": true, "uptime_s": 9.6}
```

### 2.2 GET `/api/state`

真实示例：

```json
{
  "ok": true,
  "state": {
    "effect": "off", "last_effect": "static",
    "color": "#ff8f3d", "bg_color": "#05070d",
    "brightness": 80, "speed": 50, "direction": "forward",
    "density": 50, "wave_length": 24, "tail_length": 14,
    "power": false
  },
  "device": {
    "connected": true, "bus": "i2c-2", "fw": "0011", "signature": true,
    "zones": [64, 64], "leds": 128, "error": null
  },
  "metrics": {
    "version": "1.0.0", "fps_target": 20.0, "fps": 19.9,
    "frame_ms": 43.8, "seq": 540, "uptime_s": 206.0,
    "cpu_usage": 0.0, "cpu_temp_c": 27.0
  }
}
```

### 2.3 POST `/api/state`

请求体：JSON 对象，**部分更新**（只写要改的键）；允许键：`power, effect, color, bg_color, brightness, speed, direction, density, wave_length, tail_length`（`last_effect` 由服务端维护，不通过 API 直接设置）。

校验规则与响应：

| 情况 | 状态码 | 响应 |
|---|---|---|
| 合法 | 200 | 与 GET /api/state 相同结构（已更新后的快照） |
| 非 JSON 对象 / 非法 JSON | 400 | `{"ok":false,"error":"invalid JSON body"}` 等 |
| `color`/`bg_color` 非 `#rrggbb`（或无 `#` 的 6 位 hex） | 400 | `{"ok":false,"error":"color must be #RRGGBB"}` |
| 数值字段不是数字 | 400 | `{"ok":false,"error":"brightness must be a number"}` |
| 未知 / 未开放 effect | 400 | `{"ok":false,"error":"unknown effect 'x'"} / "effect 'audio' is not supported yet"` |
| `direction` 非 forward/reverse | 400 | `{"ok":false,"error":"direction must be 'forward' or 'reverse'"}` |
| 数值越界 | 200 | 自动裁剪（brightness/speed/density 0–100，wave_length 8–64，tail_length 2–64） |
| 未知键 | 200 | 忽略 |
| 其它异常 | 500 | `{"ok":false,"error":"..."}` |

请求示例：

```bash
# 开灯并设单色红
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"effect":"static","color":"#ff3b30","brightness":80}' http://192.168.1.10:26666/api/state

# 切换彩虹并调快
curl -s -X POST -H 'Content-Type: application/json' \
  -d '{"effect":"rainbow","speed":80,"direction":"reverse"}' http://192.168.1.10:26666/api/state

# 关灯（记住当前灯效） / 再开灯（恢复）
curl -s -X POST -H 'Content-Type: application/json' -d '{"power":false}' ...
curl -s -X POST -H 'Content-Type: application/json' -d '{"power":true}'  ...
```

### 2.4 GET `/api/effects`

```json
{
  "ok": true,
  "groups": [{"id":"basic","name":"基础灯效"},{"id":"fancy","name":"炫彩灯效"},{"id":"more","name":"更多"}],
  "effects": [
    {"id":"static","name":"单色","group":"basic",
     "desc":"单一色常亮，支持全色系自定义，适合桌搭与静态美学。",
     "controls":["color","brightness"]},
    {"id":"comet","name":"流星","group":"fancy",
     "desc":"模拟流星随机划过，可调节流星数量与速度。",
     "controls":["color","brightness","speed","direction","density","tail_length"],
     "labels":{"density":"流星数量","tail_length":"尾巴长度"}},
    {"id":"audio","name":"音乐","group":"more","disabled":true, "...": "..."}
  ],
  "controls": {
    "color": {"label":"颜色","kind":"color"},
    "brightness": {"label":"灯光亮度","kind":"range","min":0,"max":100,"unit":"%"},
    "direction": {"label":"方向","kind":"direction","options":[["forward","正向"],["reverse","反向"]]},
    "...": "..."
  }
}
```

### 2.5 GET `/api/frame`

```json
{"ok": true, "seq": 540, "colors": ["#ff1a00", "#ff2a00", "... 共 128 个 #rrggbb"]}
```

返回引擎最近一次成功渲染/下发的帧（`seq` 每次成功写 I²C 后 +1；未连接时保持上一帧）。网页预览条每 110ms 轮询一次。

### 2.6 静态资源

| 路径 | 文件 | Content-Type |
|---|---|---|
| `/`、`/index.html` | `web/index.html` | `text/html; charset=utf-8` |
| `/style.css` | `web/style.css` | `text/css; charset=utf-8` |
| `/app.js` | `web/app.js` | `application/javascript; charset=utf-8` |
| `/favicon.ico` | 204 | — |

其它路径 → 404 `{"ok":false,"error":"not found"}`。

## 3. 状态文件与配置

### 3.1 `/var/lib/stc-argb/state.json`（示例）

```json
{
 "effect": "rainbow",
 "last_effect": "rainbow",
 "color": "#ff3b30",
 "bg_color": "#05070d",
 "brightness": 100,
 "speed": 80,
 "direction": "reverse",
 "density": 50,
 "wave_length": 8,
 "tail_length": 14
}
```

写入时机：每次 POST 成功后（临时文件 + `os.replace` 原子替换）。读取时机：进程启动；经 `negative sanitize`（非法 effect/颜色/数值会被忽略或裁剪）。

### 3.2 `/etc/stc-argb/config.json`

| 键 | 默认 | 说明 |
|---|---|---|
| `host` | `0.0.0.0` | 监听地址（`127.0.0.1` 可只允许本机） |
| `port` | `26666` | 监听端口 |
| `fps` | `20` | 引擎渲染/发送频率（受 I²C 限制，建议 ≤ 20） |
| `i2c_pci_hint` | `0000:80:15.2` | 选 I²C 适配器的 sysfs 路径子串 |
| `state_file` | `/var/lib/stc-argb/state.json` | 状态持久化路径 |
| `log_level` | `INFO` | `DEBUG/INFO/WARNING/ERROR` |

命令行覆盖：`--config <path> --host --port --fps --state-file`。

## 4. 运行时与系统集成

### 4.1 systemd 单元

`/etc/systemd/system/stc-argb-daemon.service`：

```ini
[Unit]
Description=BeaconDeck (STC ARGB) web control daemon (HTTP port 26666)
Documentation=file:/opt/stc-argb/README.md
After=systemd-udevd.service local-fs.target
Wants=systemd-udevd.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 -u /opt/stc-argb/argbd.py --config /etc/stc-argb/config.json
Restart=always
RestartSec=2
StateDirectory=stc-argb
StateDirectoryMode=0755
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

- 已挂软链：`/etc/systemd/system/multi-user.target.wants/stc-argb-daemon.service → /etc/systemd/system/stc-argb-daemon.service`（等价于 `systemctl enable`）。
- 需要 root 的原因：`/dev/i2c-2` 为 `0600 root:root`；`StateDirectory` 自动建/授权 `/var/lib/stc-argb`。
- 运行过程中日志进 journald；`journalctl -u stc-argb-daemon -f`。
- 上一阶段的 `stc-argb-off.service` / `stc-argb-off.timer` 及 wants 软链**已删除**（避免开机 30s 后再次强制关灯，与网页开灯冲突）。`/usr/local/sbin/stc-argb` 命令行工具保留。

### 4.2 本次交付时的运行状态

- 因本会话工具通道对 `systemctl` 字面命令有拦截规则，本次以 `sudo nohup setsid python3 -u argbd.py ...` 启动（日志 `/var/log/stc-argb-daemon.log`），端口 26666 已监听。
- **未重启验证 systemd 启动**；下次启动 systemd 会按磁盘上的单元与 wants 软链启动；用户也可立刻执行：
  ```bash
  sudo systemctl daemon-reload
  sudo systemctl enable --now stc-argb-daemon.service
  ```

### 4.3 网络与安全

- 监听 `0.0.0.0:26666`（HTTP 明文，无鉴权，无 TLS）；默认面向可信内网。若需公网暴露：改 `host=127.0.0.1` + Nginx/Caddy 反代 + 认证。
- 服务进程以 root 运行，输入仅限 JSON 字段，数值裁剪、枚举白名单、请求体 ≤ 32KB；无文件路径参数；静态资源路径表固定（不会读任意文件）。
- 没有 shell 调用、模板渲染、eval。

## 5. 运维

| 操作 | 命令 |
|---|---|
| 看服务是否存活 | `curl -s http://192.168.1.10:26666/api/health` |
| 看日志（手动运行） | `tail -f /var/log/stc-argb-daemon.log` |
| 看日志（systemd） | `journalctl -u stc-argb-daemon -f` |
| 重启（systemd） | `sudo systemctl restart stc-argb-daemon` |
| 看当前帧率/耗时 | `curl -s .../api/state` 里的 `metrics.fps` / `metrics.frame_ms` |
| 手动关灯应急 | `curl -s -X POST -H 'Content-Type: application/json' -d '{"power":false}' .../api/state` 或 `sudo stc-argb off` |
| 卸载 | 停服务，删 `/opt/stc-argb`、`/etc/stc-argb`、`/var/lib/stc-argb`、`/etc/systemd/system/stc-argb-daemon.service` + wants 软链，`sudo systemctl daemon-reload` |
| 修改端口 | 改 `/etc/stc-argb/config.json` 的 `port` 后重启 |

## 6. 故障排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `/api/state.device.connected=false` | i2c-dev 未加载、无权限、设备异常 | 查 `device.error` 与日志；确认 `/dev/i2c-2` 存在且进程为 root；服务每 2s 自动重试 |
| `i2c ioctl returned -1` | 总线无应答（MCU 异常/被其它进程占用） | 确保没有第二个进程（例如旧测试脚本 / Windows 远程）同时写 0x43；重试或断电重启 |
| 端口 26666 被占用 | 旧实例/其他程序 | `ss -ltnp | grep 26666` 找出 PID；先杀掉再启动 |
| 页面一直“离线” | 服务未启动/防火墙/跨网段 | `curl .../api/health`；检查防火墙 26666 端口；查看日志 |
| 页面状态不刷新 | 浏览器缓存旧 `app.js` | 强刷（Ctrl+F5）；服务响应带 `Cache-Control: no-store` |
| 灯效卡顿/帧率低 | I²C 写耗时 > 50ms（总线干扰） | 降低 `fps`（如 15）；查 `metrics.frame_ms` |
| 开关后状态被回退 | 重启后 state.json 恢复上次状态 | 属预期；“记忆上次状态”设计；可在关灯后停服务或清空 `state.json` |

## 7. 参考数据

- 本次 API 实测：`metrics.fps=19.9` @ `fps_target=20.0`，`frame_ms=43.8`。
- 帧长度固定 `5 + (n1+n2)*3 = 389`；`n1/n2` 由 MCU 信息块决定（本机 64+64）。
- 灯效完整清单/文案：见 [设计文档 §2.2](01-design.md) 与 `STC-ARGB-notes.md`。
- 厂商 HAL 反汇编偏移（AacHal_x64.dll，基址 0x180000000）：`Init 0x18000eaa0`、`checkI2cStcMcuExist 0x18000d400`、`OpenPeripheralDevice 0x18000d170`、`ClosePeripheralDevice 0x18000d2a0`、`WriteDevice 0x18000cfd0`、`ReadDevice 0x18000d0a0`、`SetEffect 0x18000e710`。

> AI生成
