# 01 · 设计文档 — 锋火台 BeaconDeck

> 项目：**锋火台 BeaconDeck** — Lecoo 联想 斗战者 锋7000（LecooH810 / 铭瑄商科 H810M）Linux ARGB 灯控台
> 版本：v1.0.0 · 日期：2026-12-24
> 关联：[实现文档](02-implementation.md) · [技术文档](03-technical.md) · [测试文档](04-test.md) · [硬件调研笔记](../STC-ARGB-notes.md)

---

## 1. 背景

这台来酷 斗战者 锋7000（LecooH810，实际铭瑄/商科 H810M 平台）主板的机箱 ARGB 灯（4 把风扇 + 斗魂铭牌等，共 128 颗）由一颗 **STC 单片机** 通过 I²C 控制：

- ACPI 设备 `STC0001`（SSDT `STCARGB`），挂在 `_SB.PC02.I2C2`（Linux 下 `i2c-2`，PCI `0000:80:15.2`），I²C 地址 **0x43**；
- 固件没有内置灯效，只有一条写命令（SetEffect）：`00 53 02 40 40` + 128 组 `(G,R,B)` 共 389 字节；
- Windows 上的 **MAXSUN Sync 2** 在用户态逐帧算颜色，再通过 `AacHal_x64.dll` → `\\.\STC0001` 驱动下发。

上一阶段已经完成协议逆向并做出命令行原型 `stc-argb`（见 `STC-ARGB-notes.md`）。本次要在 Linux 上提供**后台常驻服务 + 网页控制台**，让用户不依赖 Windows 软件即可开关、调色、切换灯效。

## 2. 需求

### 2.1 用户原始需求（2026-12-24）

1. 后台服务、网页常驻：监听端口 **26666**；
2. 网页里可以设置：**开、关、色彩、变化格式（灯效模式）等**；
3. 操作效果**对标 Windows 上的设置软件**（MAXSUN Sync 2）；
4. 交付完整的设计文档、实现文档、技术文档、测试文档。

### 2.2 需求来源：Windows MAXSUN Sync 2

用户未见过 Windows 软件运行效果，要求上网找运行效果图作为 requirement 参考。参考截图（官方宣传页，MAXSUN Sync Beta 界面）：

![MAXSUN Sync 参考界面](images/reference-maxsun-sync.jpg)

本机（斗战者 锋7000）机箱灯效参考：

![斗战者锋7000 机箱 RGB 灯效](images/case-feng7000-rgb.jpg)

![斗战者锋7000 灯效细节（公开宣传页）](images/case-feng7000-rgb-detail.png)

参考界面要点：
- 深色控制台窗口，左侧设备/灯效列表，右侧参数区，右上角「应用」按钮；
- 灯效按组呈现（后期 Sync 2 分「基础灯效 / 炫彩灯效」）；
- 右侧参数随灯效变化：颜色、亮度、速度、方向、密度等。

另结合从 **MaxsunSync2.exe（.NET）** 提取的枚举与中文资源（详见 `STC-ARGB-notes.md` §4）确定灯效清单与文案：

| 枚举（EffectMode） | 中文名 | 说明（MAXSUN 原文案） |
|---|---|---|
| Off (11) | 关灯 | 关闭灯光，停止当前效果。 |
| Static (8) | 单色 | 单一色常亮，支持全色系自定义，适合桌搭与静态美学。 |
| Breath (2) | 呼吸 | 单一色渐变明暗交替模拟呼吸节奏，可调闪烁频率。 |
| ColorCycle (3) | 循环 | 多色自动切换，速度可调，营造活跃动态氛围。 |
| Rainbow (6) | 彩虹 | 动态彩虹色流效果，呈流水状过渡。 |
| Wave (10) | 波浪 | 模拟海浪一样一波一波的划过，可调节速度和波浪大小。 |
| Comet (4) / CyclingComet | 流星 | 模拟流星随机划过，可调节流星数量与速度。 |
| StarrySky (7) | 星夜 | 模拟星空闪烁，支持星空底色和星星密度、颜色调节。 |
| Smart (9) | 智能 | 实时关联 CPU/GPU 温度/使用率触发颜色梯度变化。 |
| Audio (0) | 音乐 | 解析音频数据，灯光随音量/节奏变化（细分：频谱/峰值波/三段）。 |
| InputReactive (5) | 键闪 | 默认灯灭，点击键鼠触发亮灯，随操作频率形成节奏光效。 |

通用参数（EffectParameter）：颜色 Color、速度 Speed、方向 Direction、密度 Density、亮度 Brightness。灯效专属参数：波浪长度、尾巴长度、区段大小、低频/中频/高频色、低温/高温范围等。

### 2.3 本版范围

**做（v1.0）**
- HTTP 后台服务（Python 标准库，无第三方依赖），systemd 常驻，端口 26666；
- 网页控制台（桌面 + 移动端响应式）：总开关、灯效选择、颜色（主色/背景色 + 预设 + 取色器）、亮度、速度、方向、密度、波浪长度、尾巴长度；
- 灯效：关灯、单色、呼吸、循环、彩虹、波浪、流星、星夜、智能（共 9 个可用）；
- 实时 128 格 LED 预览条（由服务端当前帧驱动）、连接状态/设备信息/FPS 显示；
- JSON API + 状态持久化（重启恢复）+ 健康检查；
- 单元测试、API 端到端测试、Playwright UI 测试。

**不做 / 暂缓（v1.x）**
- 音乐（Audio）：需要捕获系统音频并计算频谱，留待下一版；
- 键闪（InputReactive）：需要监听 `/dev/input` 全局键鼠事件，留待下一版；
- 智能的 GPU 传感器：v1.0 用 CPU 使用率 + CPU 温度替代（本机无可用 GPU 占用接口）；
- 逐颗灯与物理风扇/铭牌的 LED 映射；
- 账户/鉴权、HTTPS（当前为可信局域网内使用）。

## 3. 用户与核心用例

| 编号 | 角色 | 场景 | 系统行为 |
|---|---|---|---|
| UC-1 | 用户 | 打开 `http://<主机>:26666/` | 显示当前灯效、状态、设备信息、实时灯带预览 |
| UC-2 | 用户 | 点击「灯光总闸」 | 关：发全黑帧，记住上次灯效；开：恢复上次灯效 |
| UC-3 | 用户 | 点选「单色」并拖取色器 | 实时（约 110ms 节流）更新灯色；刷新页面/重启后保持 |
| UC-4 | 用户 | 选择「呼吸/彩虹/波浪/流星/星夜/循环/智能」 | 服务端 20fps 连续渲染帧并下发，页面预览条同步变化 |
| UC-5 | 用户 | 调亮度/速度/方向/密度/波浪/尾巴 | 参数即时生效，不同灯效只显示相关参数 |
| UC-6 | 用户 | 点「应用」 | 把当前全套状态再提交一次并提示「已应用到灯光」 |
| UC-7 | 运维 | `GET /api/health` | 返回服务存活、设备连接、版本、运行时长 |
| UC-8 | 系统 | 重启主机 | 服务自动启动（systemd），恢复 `state.json` 中上次状态；无文件则默认关灯 |

## 4. 总体架构

```mermaid
flowchart LR
  subgraph Client[浏览器]
    UI[网页控制台<br/>index.html + app.js + style.css]
  end
  subgraph Host[主机服务 argbd.py]
    HTTP[ThreadingHTTPServer<br/>:26666]
    STATE[(state dict + Lock<br/>state.json 持久化)]
    ENG[Engine 线程<br/>20 fps tick]
    REN[effects.Renderer<br/>灯效渲染]
    HW[hw.STCDevice<br/>I2C_RDWR ioctl]
  end
  subgraph Board[主板]
    MCU[STC MCU 0x43<br/>SetEffect 389B]
    LED[128 颗 ARGB LED<br/>64 + 64 两段]
  end
  UI -- GET /api/state /api/frame /api/effects --> HTTP
  UI -- POST /api/state --> HTTP
  HTTP <--> STATE
  ENG -- 读快照 / dirty --> STATE
  ENG --> REN --> HW -- /dev/i2c-2 --> MCU --> LED
  HTTP -- /api/frame 取最新帧 --> STATE
```

关键设计决定：

1. **单进程、双线程**：HTTP 线程负责页面/API；引擎线程独占 I²C 写入。Python 标准库即可，无 pip 依赖，部署简单。
2. **引擎线程渲染 → 发送**：渲染结果（128 个 RGB）同时缓存为 `latest_frame`，供 `/api/frame` 给网页预览条使用（与真实灯带同源）。
3. **状态以服务端为准**：所有修改走 `POST /api/state` 部分更新；服务端做校验/裁剪并落盘；前端轮询 `/api/state` 做多标签页/重启同步。
4. **软件渲染，无硬件灯效模式**：与 Windows 版一致，所有动态效果都是连续帧。
5. **默认关灯 + 记忆上次状态**：空状态时 `effect=off`；文件存在则按上次恢复。

## 5. 状态模型

| 字段 | 类型 | 取值 / 范围 | 默认 | 说明 |
|---|---|---|---|---|
| `effect` | string | `off,static,breath,colorcycle,rainbow,wave,comet,starrysky,smart` | `off` | 当前灯效；`off` 即关灯 |
| `last_effect` | string | 非 `off` 的可用灯效 | `static` | 关灯时记住的上次灯效，`power=true` 时恢复 |
| `color` | string | `#rrggbb` | `#ff8f3d` | 主色/效果色/星夜星色 |
| `bg_color` | string | `#rrggbb` | `#05070d` | 星夜背景色 |
| `brightness` | int | 0–100 | 80 | 灯光亮度（全局缩放 RGB） |
| `speed` | int | 0–100 | 50 | 各类动画速率 |
| `direction` | string | `forward` / `reverse` | `forward` | 流动方向（彩虹/波浪/流星） |
| `density` | int | 0–100 | 50 | 流星数量（映射 1–8 颗）/ 星夜星星密度 |
| `wave_length` | int | 8–64 | 24 | 波浪长度（每波占用的 LED 数） |
| `tail_length` | int | 2–64 | 14 | 流星尾巴长度（LED 数） |
| `power` | bool | 响应派生 / 请求可写 | — | `power = (effect != "off")` |

规则：
- `POST effect=<非 off>` 自动视为开灯；`effect=off` / `power=false` 会先把当前 effect 写入 `last_effect` 再关灯；
- `power=true` 时若当前为 `off`，恢复 `last_effect`（非法则回落 `static`）；
- 数字越界**裁剪**而不是报错；类型错误 / 非法颜色 / 未知灯效 / 未开放灯效返回 400；
- `audio`、`input` 存在于目录但 `disabled=true`，不可被选择。

## 6. 灯效设计（对照 MAXSUN Sync 2）

所有效果函数形式为 `frame = f(state, t, dt)`，t 为引擎启动后的秒数，128 颗灯按索引 0..127 排列（0–63 第 1 段、64–127 第 2 段）。输出前统一乘 `brightness/100`。

| 灯效 | 旋钮 | 核心算法（v1.0） |
|---|---|---|
| **关灯** off | — | 全 0 帧 |
| **单色** static | 颜色、亮度 | 全部 LED = color × brightness |
| **呼吸** breath | 颜色、亮度、速度 | `rate = 0.20 + 0.90·speed` Hz；`level = 0.06 + 0.94·(0.5 − 0.5cos(2π·rate·t))`；整灯同色 × level |
| **循环** colorcycle | 亮度、速度 | `hue = t·(0.04+0.40·speed) mod 1`，整灯 HSV(hue,1,1) |
| **彩虹** rainbow | 亮度、速度、方向 | 每灯 `u=i/127`，`hue = u·1.22 + dir·t·(0.04+0.42·speed)`；HSV 色环 |
| **波浪** wave | 颜色、亮度、速度、方向、波浪长度 | `phase = i/wl − dir·t·(0.12+0.85·speed)`；`level = 0.06+0.94·(0.5+0.5cos(2π·phase))^2.2` |
| **流星** comet | 颜色、亮度、速度、方向、数量、尾巴长度 | `count = round(1+7·density)`（1–8）；每颗：速度/相位由确定性哈希种子给出，`phase=(t·spd+off) mod 1`，头位置 `pos=phase·(128+tail)−tail`，尾巴 `f=(1−d/tail)^2`，取各流星叠加最大值 |
| **星夜** starrysky | 颜色、背景色、亮度、速度、密度 | 每灯哈希决定是否星星（阈值 `0.04+0.42·density`）；星：随机相位/频率，`tw=0.5+0.5sin(2π(fr·(0.5+speed)·t+ph))`，强度 `(0.15+0.85·tw²)·base`；叠加背景色 |
| **智能** smart | 亮度 | `x = max(cpu_usage, clamp((cpu_temp−40)/45))`；`hue = 0.33·(1−x)` 绿→黄→红；采样 `/proc/stat`（0.25s）与 hwmon/thermal CPU 温度（1s） |
| 音乐 audio | — | v1.0 未开放（置灰 + API 400） |
| 键闪 input | — | v1.0 未开放（置灰 + API 400） |

为什么“流星”用时间确定性函数而不是持久状态：无需保存每个流星的进度，重启/切灯效后视觉随机性仍由种子保证，代码更简单且可复现。

## 7. 接口设计（概要，详规见技术文档）

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/` | 网页控制台 |
| GET | `/api/state` | `{ok, state, device, metrics}` |
| POST | `/api/state` | 部分更新，返回同 GET 快照；错误 400 `{ok:false,error}` |
| GET | `/api/effects` | 灯效目录 + 分组 + 控件元数据 |
| GET | `/api/frame` | 最新一帧 128 个 `#rrggbb`（供预览条） |
| GET | `/api/health` | 存活探针 |

## 8. 前端设计

- **视觉定位**：暗色“灯控台”（#0a0c10 石墨底 + #13171e 面板 + 细描边），与 MAXSUN Sync 的深色窗口一致但更克制；
- **签名元素**：界面强调色（`--accent`）由当前灯色实时驱动（按钮/滑块/导航高亮/背景光晕），顶部一条 **128 格 LED 实时预览带** 与真实灯带同源（`/api/frame`，110ms 轮询）；
- **版式**：左侧「灯光总闸 + 灯效导航（基础灯效 / 炫彩灯效 / 更多）」，右侧「灯效标题+描述 → LED 预览带 → 参数面板网格」；<920px 折叠单栏；
- **参数随灯效显隐**：面板由 `effects[].controls` 驱动；`density`/`tail_length` 文案随灯效变化（如流星的“流星数量 / 尾巴长度”）；流星数量显示为 `1–8 颗`；
- **交互**：点灯效即生效；颜色/滑块 110ms 节流自动提交；总开关按「关 → 记忆 last_effect；开 → 恢复」；「应用」再做一次全量提交并 toast 提示；滑块拖动/输入框聚焦时暂停轮询回填，避免抖动；
- **可达性**：语义化按钮、`role=switch`、`aria-checked/current/pressed`、可见 focus 环、`prefers-reduced-motion` 降级；
- **无外部字体/库/CDN**，断网内网可用；
- **演示素材**：现场操作录屏 `docs/media/demo.gif`（15s 节选）与 `docs/media/demo.mp4`（65s 完整版，已裁掉浏览器地址栏）。

## 9. 性能与约束

| 项 | 数值 |
|---|---|
| 帧大小 | 389 B = 5 + 128×3 |
| 实测单帧写入耗时 | ≈ 43.8 ms（100 kHz I²C） |
| 目标刷新率 | 20 fps（可配 `fps`），实测 19.9 fps |
| 理论帧率上限 | ~22 fps（受 I²C 写入限制） |
| 静态/关灯 | 仅在状态变化时发 1 帧，不持续占用总线 |
| 渲染开销 | 128 灯纯 Python 计算，< 1 ms/帧 |
| 内存/依赖 | 标准库；无第三方包；进程常驻 |

## 10. 风险与对策

| 风险 | 对策 |
|---|---|
| I²C 写失败/设备松脱 | 引擎捕获异常、标记 `device.connected=false`、每 2s 自动重连；重连成功后 `dirty=True` 重发当前帧 |
| 旧的开机自动关灯 service/timer 与守护进程冲突 | 部署时移除旧的 `stc-argb-off.service/.timer` 及 wants 软链；开机关灯改由守护进程默认状态（off）承担 |
| 重启后状态恢复与“开机默认关灯”冲突 | 默认空状态 = off；用户在网页开灯后 state.json 记录，重启按上次恢复；想永远关灯则关灯后关机即可 |
| 滑块拖动触发过多请求 | 110ms 节流合并（pendingPatch + setInterval 定时 flush） |
| 页面轮询导致“networkidle”永不触发 | 测试改用 `load` 事件等待 |
| 无鉴权被局域网他人改灯 | 文档声明仅可信局域网；如需暴露公网建议反代 + 鉴权（后续） |
| 灯效仅近似 Windows 视觉 | 文案/枚举/参数对齐 MAXSUN Sync 2；算法为独立实现的等效观感，非逐像素复刻 |

> AI生成
