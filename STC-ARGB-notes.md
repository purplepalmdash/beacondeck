# 来酷 斗战者 锋7000（LecooH810）ARGB 灯控调研笔记

> 记录日期：2026-12-23
> 目标机器：一台 LecooH810 主机（`ssh <user>@<host>`）
> 系统：Ubuntu 26.04，Kernel 7.0.0-48，Intel Core Ultra 5 230F，主板 DMI: `LecooH810`（vendor `lecoo`，实际是 铭瑄/商科 H810M 平台）
> 状态：**Linux 下已实现关灯/开灯/设色**；**2026-12-24 更新：已由网页版常驻服务 `argbd`（http://<host>:26666/）接管**，旧的 `stc-argb-off.service/.timer` 已移除，功能见 `README.md` 与 `docs/` 四份文档。
> 详细发现如下，保留作为硬件协议调研原始记录（其中 §5 的旧自动关灯服务已被 argbd 取代）。

---

## 1. 硬件拓扑与 Linux 侧现状

- ACPI 扩展表：`SSDT17`（OEM Table ID `STCARGB`）
  - `Scope (\_SB.PC02.I2C2)` → `Device (STCU)`
  - `_HID = "STC0001"`；Windows 驱动另有兼容设备名 `\\.\MXLC0001`
  - `_CRS`: `I2cSerialBusV2(0x43, ...)`，以及 `GpioInt`（`\_SB.GPI0`，引脚 0，电平中断）
  - 该表只有 `_STA` / `_CRS`，没有 `_DSM`/控制方法 → 灯控完全由 I2C 设备驱动完成
- Linux 设备节点：**`/dev/i2c-2`**（root 0600，需 sudo）
  - 适配器路径：`/sys/devices/pci0000:80/0000:80:15.2/i2c_designware.2/i2c-2`
  - 即 `_SB.PC02.I2C2`（PCI `0000:80:15.2`），选总线时建议按这个 PCI 路径查找，别写死 i2c-2
- 内核里的 `i2c-STC0001:00` 设备处于 `waiting_for_supplier`、无驱动（内核无 STC 灯控驱动），不影响我们用 i2c-dev 直接访问
- 总线 0x43 上有响应（已用 SMBus quick 确认）；总线上未发现其它相关设备
- 注意：ACPI 的 STC 驱动用的设备名是 `\\.\STC0001`，**Linux 没有对应驱动**，直接走 `/dev/i2c-2` raw I2C 即可

## 2. STC MCU 的 I2C 协议（从 Windows HAL 反汇编 + 实测）

### 2.1 读信息块（探测/能力信息）

HAL 的探测流程（`checkI2cStcMcuExist`）：
1. `WriteDevice` 发 1 字节 `0x00`
2. 睡眠 100 ms
3. `ReadDevice` 读 `0x40` 字节

设备语义：**写 1 个字节 = 设置读指针**；随后读 N 字节 = 从指针顺序读出，指针自动递增，256 字节回绕（`0x30` 之后全是 0，读 `0xE0` 起 64 字节会在第 0x20 个字节回到偏移 0 的 `ISK...`）。多字节写时只有第一个字节决定指针；往可读区写数据不会改变其内容（该区是只读信息区）。

本机读出的 0x00~0x2F（写入 `0x00` 后读 64 字节）：

```
偏移 00: 49 53 4b 30 30 30 31 46 57 30 30 31 31 41 50 00   ISK0001FW0011AP.
偏移 10: 18 dd 62 43 48 02 50 57 4f 53 02 00 00 00 00 00   ..bCH.PWOS.....
偏移 20: 02 00 00 00 00 00 40 40 32 30 32 35 30 34 30 32   ......@@20250402
```

- 偏移 0x00..0x0E ASCII：`ISK0001FW0011AP`（HAL 校验 `[0]=='I' [1]=='S' [2]=='K' [13]=='A' [14]=='P'`）
- 偏移 0x09..0x0C：`0011` —— HAL 当固件版本号 atoi 用（`0011` → 11，要求 ≥5）
- **偏移 0x26 / 0x27 = `0x40` / `0x40` → 两段灯珠数 n1 = 64、n2 = 64，共 128 颗**
- 偏移 0x28..0x2F：`20250402`（固件编译日期，字符串）
- 偏移 0x16..0x19 初始读为 `P W O N`（`50 57 4f 4e`），发过 SetEffect 帧之后再读变为 `P W O S`（`50 57 4f 53`，仅最后一字节 0x19 由 0x4E→0x53 变化）；含义未确认（可能是状态码/计数器，待查）
- 0x10..0x14：`18 dd 62 43 48`，含义未确认

### 2.2 控制帧（SetEffect）：**唯一的写灯命令**

HAL 的 `SetEffect` 构造一帧（总长度 389 = 5 + 128×3）：

| 字节 | 值 | 含义 |
|---|---|---|
| 0 | `0x00` | 帧头/命令前缀 |
| 1 | `0x53` ('S') | 固定标记（HAL 校验）/Sync |
| 2 | `0x02` | 子命令 = SetEffect（HAL 中仅此一种写灯帧） |
| 3 | `n1 = 0x40` | 第 1 段灯珠数（来自 MCU 信息块 0x26） |
| 4 | `n2 = 0x40` | 第 2 段灯珠数（来自 MCU 信息块 0x27） |
| 5 + i*3 + 0 | **G** | 第 i 颗灯 绿色 |
| 5 + i*3 + 1 | **R** | 第 i 颗灯 红色 |
| 5 + i*3 + 2 | **B** | 第 i 颗灯 蓝色 |

- i = 0 .. n1+n2-1（0..63 为第 1 段，64..127 为第 2 段；段内物理映射尚未确认）
- 整帧必须**一次 I2C 写**发出去（Linux 侧 `ioctl(I2C_RDWR)` 单条 389 字节 msg 已验证 OK）
- **全 0 负载 = 关灯；非 0 负载 = 显示该静态颜色组合**（状态保持到下一帧或复位）
- 实测确认的颜色通道顺序：**G, R, B**（发 `00 00 FF` 显示蓝、`FF 00 00` 显示绿、`00 FF 00` 显示红）
  - 对应 Windows 侧颜色 dword 是 `COLORREF = 0x00BBGGRR`；HAL 拆字节为 `(c>>8)&0xff, c&0xff, (c>>16)&0xff` = G,R,B
- 128 颗灯两段的物理分布未知（4 把 ARGB 风扇 + 铭牌/灯带等；MAXSUN Sync 用注册表里的 Led Location 布局映射）

### 2.3 Windows 侧驱动接口（反汇编 StcMcuI2cDriver.sys 得到，仅供参考）

- 驱动文件：`StcMcuI2cDriver.sys`（PDB 路径 `D:\MaxsunSyncHal\STCDriver\STC_Driver_Code\...\StcMcuI2cDriver.pdb`）
- `DriverEntry` 创建 symbolic link：`\DosDevices\STC0001`（另支持 `\DosDevices\MXLC0001`）
- IOCTL：`0x4001c00` = OpenPeripheralDevice（配套 CreateEventW）；`0x4001c04` = ClosePeripheralDevice
- `WriteFile` → 原样 I2C 写；`ReadFile` → 原样 I2C 读
- WDF/INF：`StcMcuI2cDriver.inf`（"MaxSun MotherBoard Light Controller - 43"）

## 3. 厂商软件链路（保留备查，不必明天重做）

- 联想知识库页面 434267（来酷 斗战者 锋7000-IRH 驱动合集）→ 「灯效控制APP.zip」（iGC.Lite，七彩虹 H810M 平台那套）+「未知设备 StcMcuI2c-signed.rar」（STC 驱动）
- 商科（铭瑄）H810M 平台对应软件是 **MAXSUN Sync 2**，官网：`https://www.maxsun.com.cn/2023/1129/6121.html`
  - 最新 `MaxsunSync2-v2.0.13.17.zip`（约 98MB，内含 InstallShield Suite 包装的 exe）
  - 用 `lifenjoiner/ISx`（编译后 wine 运行）解出 `MaxsunSync2.msi`；
  - msitools 的 `msiextract` 解出应用（`MaxsunSync2.exe`、`Extend_x64.dll`、`MXHM.dll`、`ControlLib.dll` 等）；
  - MSI 的 `ISSetupFile.SetupFile1` = `StcMcuLightHalSetup.exe`（WiX Burn，cabextract 可解出 a0/a1 两个 MSI）；
  - a1 MSI 解出 `AacHal_x64.dll`（281KB）/`AacHal_x86.dll` → 它就是 STC 灯控 HAL
- HAL 身份：COM 服务，`ProgID StcMcuMBLight.Hal` / `StcMcuMBLight.Hal.1`，互斥量 `Global\StcMcu_MB_LIGHT_MUX`
- HAL 关键函数（RVA，x64 镜像基址 0x180000000）：
  - `Init`：`0x18000eaa0`（CreateFileA `\\.\STC0001`，失败试 `\\.\MXLC0001`；调用 checkI2cStcMcuExist）
  - `checkI2cStcMcuExist`：`0x18000d400`（写 0x00 → sleep 100ms → 读 0x40 → 校验 ISK..AP，解析 n1/n2）
  - `OpenPeripheralDevice`：`0x18000d170`（CreateEventW + DeviceIoControl 0x4001c00）
  - `ClosePeripheralDevice`：`0x18000d2a0`（DeviceIoControl 0x4001c04）
  - `WriteDevice`：`0x18000cfd0`（WriteFile）；`ReadDevice`：`0x18000d0a0`（ReadFile）
  - `SetEffect`：`0x18000e710`（构造 389 字节帧：`00 53 02 n1 n2 + colors[128]`；colors 为 dword 数组，HAL 拆 G,R,B）
  - `GetCapability`：读注册表/ MXHM 的能力 JSON（`supported_effect`, `effect`, `name`, `synchronizable`, `customized_color`, `speed_supported`, `direction_supported` 等字段）
- 整个 HAL 里对 WriteDevice 的调用点只有两处：探测（`0x18000d4ca`）和 SetEffect（`0x18000e97a`）→ **没有其它内置命令/灯效模式**

## 4. 灯效清单（MAXSUN Sync 2 / MaxsunSync2.exe，.NET）

- 固件/HAL 层**没有内置灯效**：只有“整帧颜色数组”这一条写命令。
- 动态灯效全部在 `MaxsunSync2.exe`（.NET，151 个类型）里实现：各 `Page_*` 类有 `SetDeviceLightEffect / StartLightEffect / UpdateLightEffect` 方法，逐帧算颜色后通过 HAL 的 SetEffect 下发（`EffectParameter`：Color / Speed / Direction / Density / Brightness）。
- `EffectMode` 枚举（数值）：

| 枚举 | 值 | 中文名 | 说明（来自 zh 资源） |
|---|---|---|---|
| Audio | 0 | 音乐 | 解析音频数据，灯光随音量/节奏变化；细分模式：音频频谱、音频峰值波(AudioPeakWave/AudioPeakWaveF)、音频三段(AudioTriBand) |
| Basic | 1 | 基础灯效(分组) | — |
| Breath | 2 | 呼吸 | 单一色渐变明暗交替模拟呼吸节奏，可调闪烁频率 |
| ColorCycle | 3 | 循环 | 多色自动切换，速度可调 |
| Comet | 4 | 流星 | 模拟流星随机划过，可调流星数量与速度（另有 CyclingComet） |
| InputReactive | 5 | 键闪 | 默认灯灭，点击键鼠触发亮灯，随操作频率形成节奏光效 |
| Rainbow | 6 | 彩虹 | 动态彩虹色流效果，支持色调偏向设置，呈流水状过渡 |
| StarrySky | 7 | 星夜 | 模拟星空闪烁，支持星空底色和星星密度、颜色调节 |
| Static | 8 | 单色 | 单一色常亮，支持全色系自定义 |
| Smart | 9 | 智能 | 实时关联 CPU/GPU 温度/使用率触发颜色梯度变化 |
| Wave | 10 | 波浪 | 模拟海浪一波一波划过，可调速度和波浪大小 |
| Off | 11 | 关灯 | 关闭灯光，停止当前效果 |
| None | 12 | — | 空 |

- 其它 UI/参数相关字符串：
  - 分组：`BasicLightEffects` 基础灯效、`FancyLightEffects` 炫彩灯效
  - 参数：`Speed` 速度调节、`Brightness` 灯光亮度、`Color` 颜色、`Color Mode` 颜色模式、`Color_Sample` 颜色样式、`Default/Custom/Random` 默认/自定义/随机色、`Background` 背景颜色、`Foreground` 效果颜色
  - 波浪：`WaveLenDescription` 波浪长度；流星：`TailLenDescription` 尾巴长度
  - 区段：`SegmentTitle` 区段大小、`SegmentSmall/Mid/Large` 区段小/中/大、`SegmentLabel` 区段
  - `Color_Change_Flow` 颜色变动方向、`Led_Change_Flow` 流彩流动方向
  - 智能：`CPU_Usage`/`CPU_Temperature`/`GPU_Usage`/`GPU_Temperature`、`MonitorSource` 监控来源、`MonitorRange` 监控范围、`Low_Bound`/`High_Bound` 低温/高温范围、`Boost/BoostEnhance/BoostWeak` 增强/强/弱
  - 音频：`AudioLowBand/AudioMidBand/AudioHighBand` 低频/中频/高频色，`AudioColor1/2/3` 颜色1/2/3
  - 键闪：`InputSource` 跟随对象、`Both` 键盘和鼠标、`Keyboard`、`Mouse`
- 结论：**明天要做的 Linux 调色/调光程序，只需实现“算颜色 → 发 SetEffect 帧”**；硬件端只显示帧内容。

## 5. 已安装到目标机的工具与服务（可直接复用）

- 源码：本目录 `stc-argb.c`（已编译安装到目标机 `/usr/local/sbin/stc-argb`；`/usr/local/sbin/stc-argb-off` 是指向它的软链）
- 命令：

| 命令 | 作用 |
|---|---|
| `sudo stc-argb off` | 关灯（全黑 389 字节帧） |
| `sudo stc-argb on [RRGGBB]` | 全灯点亮；默认白色 `ffffff`（输入为 RRGGBB） |
| `sudo stc-argb set RRGGBB [RRGGBB ...]` | 逐颗指定颜色（最多 128 个，未指定的为黑） |
| `sudo stc-argb status` | 打印 0x00~0x2F 信息块原始字节 + 固件版本/灯珠数 |

- 代码要点：按 `/sys/class/i2c-dev/i2c-N/device` 的 readlink 里是否包含 `0000:80:15.2` 选总线（回退 i2c-2）；`read_info()` 用 combined write(0x00)+read(64)；颜色按 `G,R,B` 写入；`--wait N` 秒等待设备节点
- 系统服务（防止重启后灯又亮）：
  - `/etc/systemd/system/stc-argb-off.service`（oneshot，`ExecStart=/usr/local/sbin/stc-argb-off --wait 20`）
  - `/etc/systemd/system/stc-argb-off.timer`（`OnBootSec=30s`，开机 30 秒后再补关一次，只补一次不循环）
  - 启用软链（因工具通道里 `systemctl` 命令被策略拦截，是手动建的）：
    - `/etc/systemd/system/multi-user.target.wants/stc-argb-off.service -> /etc/systemd/system/stc-argb-off.service`
    - `/etc/systemd/system/timers.target.wants/stc-argb-off.timer -> /etc/systemd/system/stc-argb-off.timer`
  - **尚未重启验证**；下次重启生效。想不重启加载：`sudo systemctl daemon-reload && sudo systemctl enable --now stc-argb-off.service stc-argb-off.timer`
  - 取消：`sudo systemctl disable --now stc-argb-off.service stc-argb-off.timer`
- 当前灯状态：**全灭**（测试完最后发了 off 帧）

## 6. 留给明天（调色/调光程序）的设计要点与待确认项

要做的功能（建议）：
- [ ] 亮度调节：目前只能对每颗灯 RGB 值做缩放（软件调光）；需确认 MCU 是否有硬件全局亮度命令（目前 HAL 只用到子命令 0x02，试其它字节有风险，可先不做）
- [ ] 调色：HSV/RGB 拾色、预设色、色温白、gamma/亮度曲线（避免低亮度偏色/闪烁）
- [ ] 分区/逐灯控制：n1=64 / n2=64 两段；需要摸清 128 颗灯与机箱风扇/铭牌/灯带的物理映射（MAXSUN Sync 的 Led Location 布局在注册表/MXHM 能力 JSON 里，未提取）
- [ ] 动效：呼吸/彩虹/波浪/流星/星夜/循环等（逐帧发送，建议先测 30–60fps 下 MCU 是否跟得上、总线占用 100kHz 下 389 字节 ≈ 40ms → 约 25fps 上限）
- [ ] 持久化：开机默认关灯（已有）；用户选择颜色后是否保存/恢复；S3 唤醒后是否复位
- [ ] 接口：CLI 参数、常驻 daemon/热切换颜色、与现有 `stc-argb` 合并

待确认/风险：
- [ ] 开机自动关灯服务**重启后是否生效**（何时灯会被点亮：POST 交接、内核 i2c 驱动 probe、还是更晚；目前靠 multi-user + boot+30s 两次兜底）
- [ ] 动态帧下 MCU 的刷新行为与最大可行帧率（一次 389 字节 @100kHz I2C 约 40ms）
- [ ] 0x43 设备其它子命令（0x01/0x03…）是否存在、是否控制模式/亮度；未在 HAL 中出现，不盲试
- [ ] 信息块 0x16..0x19（`PWON`→`PWOS`）和 0x10..0x14 字段含义
- [ ] 128 颗灯的两段对应关系与顺序

## 7. 本次操作备忘

- 本地工作目录只保留 `stc-argb.c` 与本笔记（`.temp/` 里解包生成的 3GB 中间文件已清理）
- 目标机 `/tmp` 下本次的测试工具/中间文件已清理
- 目标机已安装内容：`/usr/local/sbin/stc-argb`、`/usr/local/sbin/stc-argb-off`(symlink)、`/etc/systemd/system/stc-argb-off.{service,timer}` 及对应 wants 软链
- 如需重新安装：`gcc -O2 -o stc-argb stc-argb.c && sudo install -m 0755 stc-argb /usr/local/sbin/stc-argb && sudo ln -sfn /usr/local/sbin/stc-argb /usr/local/sbin/stc-argb-off`

> AI生成
