# 锋火台 · BeaconDeck

> **Lecoo 联想 斗战者 锋7000**（LecooH810 / 铭瑄商科 H810M 平台）主板 ARGB 灯效的 Linux 灯控台
> 网页常驻控制 + 后台守护进程，经 I²C 驱动主板 STC 单片机（128 颗 LED）
>
> 仓库：[GitHub](https://github.com/purplepalmdash/beacondeck) · [Gitee（镜像）](https://gitee.com/dash1218/beacondeck)

![斗战者锋7000 机箱 RGB 灯效（公开宣传图，仅作机型灯效示意）](docs/images/case-feng7000-rgb.jpg)

![网页控制台界面](docs/images/ui-02-static.png)

## 背景

来酷斗战者锋7000 的 ARGB 灯光（4 把机箱风扇 + 斗魂铭牌等，共 128 颗）由主板上一颗 **STC 单片机** 经 I²C 控制。Windows 下由官方 **MAXSUN Sync 2** 软件操作；Linux 下既没有驱动也没有控制软件，BIOS 里关掉灯效后一进 Linux 又会亮起。

## 目的

在 Linux 上做出与 Windows 软件对等的灯控体验：

- 开机默认关灯，网页里随时 **开 / 关、调色、切换灯效**，状态重启可恢复；
- 提供完整的设计 / 实现 / 技术 / 测试文档，以及可复用的 JSON API；
- 不依赖 Windows、不依赖第三方 Python 包（仅标准库）。

## 技术思路：从 Windows 方案反推 Linux 实现

1. **定位硬件**：ACPI 扩展表 `STCARGB` 声明了 I²C 设备 `STC0001`（`_SB.PC02.I2C2` → Linux `i2c-2`，地址 **0x43**）。设备信息块（写 `0x00` 再读 64 字节）给出 `ISK0001FW0011AP` 与两段灯数 `64+64`。
2. **还原协议**：从官方 Windows 软件包里解出 `AacHal_x64.dll` 与 `StcMcuI2cDriver.sys`，反汇编确认固件**没有内置灯效**，唯一的写灯命令是 `SetEffect`：

   ```
   00 53 02 40 40 + 128 × (G, R, B)      → 389 字节，一次 I2C 写
   全 0 = 关灯；非 0 = 显示该颜色
   ```

   通道顺序（G,R,B）和关灯/开灯指令均在实机上验证过；Windows 上所有动态灯效（呼吸、彩虹、波浪……）都是上位机逐帧算颜色再下发。
3. **Linux 复刻**：Python 守护进程 `argbd` 用软件渲染同样的灯效，以 20 fps 生成同一格式的帧，经 `/dev/i2c-2` 写给 STC 单片机；HTTP 服务监听 **26666** 端口提供网页与 API（`ThreadingHTTPServer` + 单引擎线程）。
4. **性能对齐**：单帧 389 字节在 100 kHz I²C 上实测 ~43.8 ms，所以选择 20 fps（实测 19.9 fps）。

> 详细逆向过程与寄存器/帧格式见 [STC-ARGB-notes.md](STC-ARGB-notes.md)。

## 当前效果

网页控制台（深色灯控台，强调色跟随当前灯色，顶部 128 格 LED 实时预览带）：

- **开关**：总开关关灯并记住上次灯效，再开秒恢复；
- **颜色**：取色器 + hex 输入 + 10 个预设色 + 星夜背景色；
- **9 个可用灯效**（对照 MAXSUN Sync 2 的枚举与中文文案）：关灯、单色、呼吸、循环、彩虹、波浪、流星、星夜、智能；
- **参数**：亮度、速度、方向、密度（流星数量 1–8 颗 / 星夜密度）、波浪长度、尾巴长度；面板随灯效自动显隐；
- **音乐 / 键闪**：保留 Windows 里的入口，但标记「未开放」（置灰，API 返回 400）；
- **API**：`GET/POST /api/state`、`GET /api/effects`、`GET /api/frame`、`GET /api/health`；
- **持久化**：`state.json` 自动保存、重启恢复（空状态默认关灯）。

更多界面：[单色](docs/images/ui-02-static.png) · [彩虹](docs/images/ui-03-rainbow.png) · [流星](docs/images/ui-04-comet.png) · [星夜](docs/images/ui-06-starrysky.png) · [移动端](docs/images/ui-09-mobile.png)

## 部署（Linux 主机，需 root 访问 `/dev/i2c-2`）

```bash
# 1) 代码放到 /opt/stc-argb
sudo mkdir -p /opt/stc-argb && sudo cp -r argbd/* /opt/stc-argb/
# 2) 配置
sudo mkdir -p /etc/stc-argb
sudo cp argbd/config.example.json /etc/stc-argb/config.json
# 3) systemd
sudo cp argbd/stc-argb-daemon.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now stc-argb-daemon.service
# 4) 浏览器打开 http://<主机IP>:26666/
```

API 速览（示例 IP 为占位）：

```bash
HOST=192.168.1.10
curl -s http://$HOST:26666/api/state
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"effect":"rainbow","speed":80,"direction":"reverse"}' \
     http://$HOST:26666/api/state
curl -s -X POST -H 'Content-Type: application/json' -d '{"power":false}' \
     http://$HOST:26666/api/state
```

## 目录结构

```
argbd/                 守护进程 + 网页 + 测试
  argbd.py             HTTP :26666 + 状态 + 引擎线程
  hw.py                STC MCU I²C 访问（SetEffect 389B）
  effects.py           灯效目录 / 校验 / 渲染器
  web/                 index.html · style.css · app.js
  tests/               test_effects.py · test_api.py · test_ui.py
  config.example.json · stc-argb-daemon.service
docs/
  01-design.md         设计文档（需求来源、架构、灯效、UI）
  02-implementation.md 实现文档（模块、算法、并发、部署）
  03-technical.md      技术文档（协议、API、配置、运维、排障）
  04-test.md           测试文档（18+39+34 用例、实测数据、截图）
  images/              界面截图、MAXSUN Sync 参考图、锋7000 机箱灯效图
STC-ARGB-notes.md      硬件协议调研与 HAL 反汇编笔记
stc-argb.c             命令行原型源码
```

## 测试

```bash
python3 argbd/tests/test_effects.py                     # 18 passed（无需硬件）
python3 argbd/tests/test_api.py http://<主机IP>:26666   # 39 passed（会真实改灯，结束自动关灯）
python3 argbd/tests/test_ui.py  http://<主机IP>:26666 docs/images   # 34 passed + 截图
```

实测：20 fps 目标下稳态 **19.9 fps**，单帧 **43.8 ms**。

## 已知限制

- 音乐（Audio）与键闪（Input）暂未实现；智能（Smart）目前用 CPU 使用率 + 温度，未接 GPU 传感器；
- 128 颗灯按 MCU 两段（64+64）顺序输出，段内与风扇/铭牌的物理对应未逐颗确认；
- 服务无鉴权、HTTP 明文，仅建议在可信内网使用；需要外网访问请加反向代理与认证。

## 文档与参考

- 文档索引：[docs/01-design.md](docs/01-design.md) · [docs/02-implementation.md](docs/02-implementation.md) · [docs/03-technical.md](docs/03-technical.md) · [docs/04-test.md](docs/04-test.md)
- 机箱灯效参考图：斗战者锋7000 官方宣传图（上方头图）与 [灯效细节图](docs/images/case-feng7000-rgb-detail.png)（公开宣传/评测页，版权归原作者，仅作机型灯效示意与需求参考）。
- Windows 界面参考：[MAXSUN Sync 官方宣传图](docs/images/reference-maxsun-sync.jpg)。

> 本项目为个人/社区逆向与 Linux 适配项目，与 Lenovo / Lecoo / MaxSun 官方无隶属关系；产品名称仅用于说明兼容机型。

> AI生成
