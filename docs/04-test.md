# 04 · 测试文档 — 锋火台 BeaconDeck

> 版本：v1.0.0 · 测试日期：2026-12-24
> 关联：[设计文档](01-design.md) · [实现文档](02-implementation.md) · [技术文档](03-technical.md)

---

## 1. 测试环境

| 角色 | 环境 |
|---|---|
| 被测主机 | 局域网自建主机（示例地址 `192.168.1.10`，下同）· Ubuntu 26.04.1 LTS · Kernel 7.0.0-48-generic · 10 核 / 62 GiB · Python 3.14.4 |
| 硬件 | 来酷 斗战者 锋7000（LecooH810）：STC ARGB MCU @ i2c-2 地址 0x43；128 灯（64+64）· fw 0011 |
| 服务 | `argbd` v1.0.0，监听 `0.0.0.0:26666`，20 fps，当前用 `nohup setsid` 启动 |
| 测试机（本机） | Python 3.12.13；Playwright（Chromium，headless）；HTTP 直连 `http://192.168.1.10:26666` |
| 测试工具 | `argbd/tests/test_effects.py`（unittest）、`test_api.py`（urllib）、`test_ui.py`（Playwright） |

## 2. 测试策略

| 层次 | 对象 | 方法 | 是否依赖硬件 |
|---|---|---|---|
| 单元测试 | `effects.py` / `hw.py` 帧打包 | 纯 Python 断言；`hw._xfer` 用桩函数捕获字节 | 否 |
| API 端到端 | HTTP 服务 + 状态机 + 真实 I²C 下发 | 真实请求 + 轮询 `/api/frame` 验证帧内容/变化 | 是（真实灯） |
| UI 端到端 | 网页（Chromium） | Playwright 点击/输入/拖滑块/断言/截图 | 是（经服务） |
| 持久化/重启 | `state.json` + 进程重启 | 设状态 → 查看文件 → kill → 重新拉起 → 比对 | 是 |
| 性能 | 引擎线程 | 读取 `/api/state.metrics`（fps、frame_ms） | 是 |

## 3. 结果总览

| 测试项 | 用例/检查数 | 通过 | 失败 | 结论 |
|---|---|---|---|---|
| 渲染器/协议单元测试 `test_effects.py` | 18 | 18 | 0 | ✅ |
| API 端到端 `test_api.py` | 39 | 39 | 0 | ✅ |
| 网页 UI `test_ui.py` | 34 | 34 | 0 | ✅ |
| 状态持久化 + 进程重启恢复 | 4 项手工断言 | 4 | 0 | ✅ |
| 性能实测 | 2 指标 | 达标 | — | ✅ 19.9 fps / 43.8 ms |
| 物理灯效目视（最终视觉） | — | 部分 | — | ⚠️ 见 §8 局限 |

> 说明：API/UI 测试会真实改变灯色并逐帧切换灯效（约 10 秒），结束时脚本自动 `power=false` 关灯。

## 4. 单元测试（18/18 通过）

命令：`python3 argbd/tests/test_effects.py`

| 分组 | 用例 | 验证点 | 结果 |
|---|---|---|---|
| 目录 | `test_effects_present` | 11 个灯效 id 齐全 | PASS |
| 目录 | `test_disabled_effects` | audio/input 置灰且不在 ENABLED_IDS | PASS |
| 目录 | `test_controls_exist` | 每个灯效的 controls 均在 CONTROL_META 中 | PASS |
| 颜色 | `test_hex` | `#RRGGBB`/`RRGGBB` 解析、非法拒绝、回写 | PASS |
| 颜色 | `test_hsv` | HSV(0/⅓/⅔)→红/绿/蓝 | PASS |
| 状态 | `test_clamp` | 越界裁剪、无 `#` 颜色、非法字符串 density 保留默认 | PASS |
| 状态 | `test_rejects_disabled_and_unknown` | 传 audio / 未知 effect 保留默认 | PASS |
| 渲染 | `test_all_enabled_effects_render` | 9 个可用灯效均输出 128×(r,g,b) 且 0..255 | PASS |
| 渲染 | `test_off_is_black` | 关灯全 0 | PASS |
| 渲染 | `test_static_scaling` | 100%/50%/0% 亮度正确缩放（255→127） | PASS |
| 渲染 | `test_breath_varies_over_time` | 呼吸随时间明暗变化 | PASS |
| 渲染 | `test_rainbow_spatial_and_temporal` | 空间多色 + 时间变化 + 亮度 0 全黑 | PASS |
| 渲染 | `test_wave_spatial` | 波浪沿灯带明暗起伏 | PASS |
| 渲染 | `test_comet_has_light` | 流星存在亮灯采样 | PASS |
| 渲染 | `test_starrysky_background_and_stars` | 背景色缩放 + 星点比背景亮 | PASS |
| 渲染 | `test_colorcycle_all_equal` | 整灯同色且随时间变色 | PASS |
| 渲染 | `test_smart_render` | 智能灯效可渲染、整灯同色 | PASS |
| 帧编码 | `test_write_frame_bytes` | 389 字节、头 `00 53 02 40 40`、`(r=1,g=2,b=3)→G,R,B=02,01,03`、地址 0x43 | PASS |

## 5. API 端到端测试（39/39 通过）

命令：`python3 argbd/tests/test_api.py http://192.168.1.10:26666`

| 分组 | 检查项 | 结果 |
|---|---|---|
| 基础接口（8） | `/api/health` 200 & ok；`device_connected=true`；`/api/effects` 11 灯效 + 3 分组 + audio/input 置灰；`/api/state` 结构/`state.power` 一致性；device 128 LED/64+64/fw 0011/connected | 8 PASS |
| 静态颜色帧（6） | `static #ff0000 100%` → `/api/frame` 128 色全 `#ff0000`；`brightness 50` → `#7f0000`；`00ff00` 无 `#` → 全 `#00ff00`（G,R,B 映射正确） | 6 PASS |
| 动态灯效（17） | rainbow 帧随时间变化、`seq` 递增、空间多色；9 个可用灯效（off/static/breath/colorcycle/rainbow/wave/comet/starrysky/smart）逐个切换成功且出 128 色帧 | 17 PASS |
| 参数与校验（8） | wave reverse + wave_length 40 接受；非法颜色 400；非法亮度 400；未开放灯效 400；未知灯效 400；非法方向 400；非法 JSON 400；越界裁剪（brightness→100，wave_length→8） | 8 PASS |
| 总开关（5） | `power=false` → effect=off 且保留 last_effect=static；关灯后帧全 `#000000`；`power=true` 恢复 static；`effect=off` → power=false | 5 PASS |
| 404（1） | 未知 API → 404 | 1 PASS |

关键输出片段：

```
  PASS  整帧为 #ff0000
  PASS  亮度 50% → #7f0000
  PASS  整帧为 #00ff00（G,R,B 映射）
  PASS  rainbow 帧随时间变化
  PASS  seq 递增
  PASS  灯效 smart     可切换并出帧
  PASS  power=false → effect=off & last_effect 保留
  PASS  关灯后整帧 #000000
RESULT: 39 passed, 0 failed
```

## 6. 网页 UI 测试（34/34 通过）

命令：`python3 argbd/tests/test_ui.py http://192.168.1.10:26666 docs/images`

| 分组 | 检查点 | 结果 |
|---|---|---|
| 初始加载（5） | 页面标题；连接状态=在线；设备胶囊含 `128 LED`/`FW 0011`；导航 11 项；audio/input 按钮 disabled | PASS |
| 单色 + 颜色（7） | 点击「单色」→ state.effect=static；标题=单色；颜色面板显示、速度面板隐藏；改色 `#ff3b30` → state.color 同步；帧预览为单色非黑 | PASS |
| 灯效/面板切换（11） | 彩虹切换、标题、显示方向/隐藏颜色；流星切换、标签「流星数量/尾巴长度」、尾巴滑块可见；波浪切换 + 滑块 speed→75（state.speed=75，显示 75%）；星夜显示背景色面板；智能隐藏颜色面板 | PASS |
| 总开关/应用（5） | 点总闸→effect=off；标签「已关闭」、aria-checked=false；再点恢复 smart；点「应用」toast 含「已应用」 | PASS |
| 预览条 & 控制台（3） | `#ledStrip` 128 格且颜色集合 > 5（动态帧驱动）；无 JS pageerror；无 console error | PASS |
| 移动端（2） | 390×844 截图成功；`scrollWidth <= innerWidth`（无横向溢出） | PASS |

脚本还保存了 9 张页面截图（见 §7）。

## 7. 截图证据

| 截图 | 内容 |
|---|---|
| ![默认](images/ui-01-default.png) | 初始加载：关灯状态（总开关关、标题「关灯」） |
| ![单色](images/ui-02-static.png) | 单色 + `#ff3b30`：颜色预设、亮度滑块、LED 预览带全红 |
| ![彩虹](images/ui-03-rainbow.png) | 彩虹：亮度/速度/方向，预览带彩虹渐变 |
| ![流星](images/ui-04-comet.png) | 流星：颜色/亮度/速度/方向/流星数量/尾巴长度 6 个参数面板 |
| ![波浪](images/ui-05-wave.png) | 波浪：speed=75% |
| ![星夜](images/ui-06-starrysky.png) | 星夜：显示「背景颜色」面板 |
| ![智能](images/ui-07-smart.png) | 智能：仅亮度参数 |
| ![关灯](images/ui-08-off.png) | 总开关关闭后（全 0 帧，预览带黑） |
| ![移动端](images/ui-09-mobile.png) | 390px 移动端布局：单列 + 导航换行 |
| ![参考](images/reference-maxsun-sync.jpg) | 需求参考：MAXSUN Sync 官方宣传页界面 |

### 现场演示视频（2026-12-24 录屏）

![演示 GIF（15s 节选：彩虹 → 关灯 → 单色换色 → 呼吸 → 循环）](media/demo.gif)

- `docs/media/demo.gif` — 15 秒节选（800×432，12 fps，约 1.0 MB），适合嵌入文档/README 直接播放；
- `docs/media/demo.mp4` — 65 秒完整录屏（H.264，1280×692，25 fps，约 1.0 MB）；
- `docs/media/demo-poster.jpg` — 封面帧；
- **脱敏处理**：原始录屏包含浏览器标签栏与地址栏（有内网地址），交付前已裁掉顶部 83px 浏览器 UI 并重新编码；原始文件不入库（`.gitignore` 忽略 `lights-*.mp4`）。

## 8. 持久化 / 重启恢复 / 性能

**持久化 + 进程重启（手工验证）：**

```
before restart : static #3366ff brightness=60
kill PID 2866 → setsid 重新启动 argbd → 端口 26666 LISTEN
after restart  : static #3366ff brightness=60 power=True
/api/frame     : ['#1e3d99', '#1e3d99', ...]   # 0x33*0.6=0x1e, 0x66*0.6=0x3d, 0xff*0.6=0x99
之后 POST power=false 收尾关灯
state.json 内容与设置一致（见技术文档 §3.1）
```

**性能实测（rainbow，brightness=100，speed=80，运行 6s 后读取）：**

```json
{"fps_target": 20.0, "fps": 19.9, "frame_ms": 43.8, "seq": 540}
```

- 单帧 389 字节写入耗时 43.2–43.8 ms（EWMA），与 100 kHz I²C 理论值吻合；
- 稳态 19.9 fps（目标 20 fps），无丢帧告警；日志无 ERROR（除修复前的旧记录）。

**systemd 单元静态检查：**

```
systemd-analyze verify /etc/systemd/system/stc-argb-daemon.service → 无 stc-argb 相关报错/告警
```

## 9. 需求验收对照

| 需求 | 实现 | 验证 |
|---|---|---|
| 后台服务、网页常驻、监听 26666 | `argbd.py` + systemd 单元 + 手动启动；`ss -ltn` 见 `0.0.0.0:26666` | `GET /api/health` 200；UI 在线 |
| 开、关 | 总开关 + `effect=off`；`power` 记忆/恢复 last_effect | API 5 项、UI 5 项 PASS；帧全黑验证 |
| 色彩 | 取色器 + 10 个预设 + hex 输入 + 背景色 | `#ff3b30`/`#00ff00`/`#3366ff` 帧断言 PASS；G,R,B 已实测 |
| 变化格式（灯效） | 9 个可用灯效 + 2 个占位（音乐/键闪） | 9 灯效切换出帧 PASS；UI 面板联动 PASS |
| 对标 Windows 软件效果 | 枚举/文案/参数来自 MAXSUN Sync 2；界面布局参考官方截图 | 设计文档 §2.2 + 参考图；灯效清单一致 |
| 完整文档 | 设计/实现/技术/测试四份 + README | 本目录 docs/ |

## 10. 局限与未覆盖项

1. **未做物理视觉逐帧目视**：无法在测试机直接看到机箱灯；本阶段通过 `/api/frame`（与下发帧同源）与上一阶段实测的关灯/全白/红/绿/蓝映射做等价验证。灯效的“好看程度”需要人眼确认。
2. **systemd 开机自启未重启验证**：单元文件与 wants 软链已就位、`systemd-analyze verify` 无错，但当前实例为 `nohup setsid` 手动启动；下次重启后需确认 `systemctl status stc-argb-daemon` 与网页可用。
3. **重启后“状态恢复”与“开机默认关灯”**：默认空状态为关灯；一旦在网页设置过状态，`state.json` 会恢复上次状态（若期望每次开机强制关灯，需在关机前关灯或清空状态文件）。
4. **音乐 / 键闪未实现**（界面置灰，API 400）。
5. **智能灯效**未接 GPU 传感器，仅 CPU 使用率/温度。
6. **128 灯物理映射未知**：按 MCU 顺序输出（64+64），未逐颗对应到 4 把风扇/铭牌。
7. **并发/长稳/安全**：未做多客户端并发压测、72h 老化、鉴权与 HTTPS（局域网临时使用可接受）。
8. **旧 CLI**：`/usr/local/sbin/stc-argb` 仍可直接操作 I²C，与守护进程同时使用会互相抢帧，日常请只使用网页/API。

## 11. 复现命令

```bash
# 单元（任意机器）
cd argbd && python3 tests/test_effects.py

# API（需要能访问服务）
python3 argbd/tests/test_api.py http://192.168.1.10:26666

# UI（需要 playwright chromium）
python3 argbd/tests/test_ui.py http://192.168.1.10:26666 docs/images

# 健康检查 / 手动测试
curl -s http://192.168.1.10:26666/api/state
curl -s http://192.168.1.10:26666/api/frame
```

> AI生成
