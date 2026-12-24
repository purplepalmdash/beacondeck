# 05 · 发布与打包文档 — 锋火台 BeaconDeck

> 版本：v1.0.0 · 日期：2026-12-24
> 关联：[设计文档](01-design.md) · [实现文档](02-implementation.md) · [技术文档](03-technical.md) · [测试文档](04-test.md)

---

## 1. 交付策略

每次 Release（tag `v*`）同时提供两类安装包：

| 产物 | 适用对象 | 说明 |
|---|---|---|
| `beacondeck_<版本>_all.deb` | **Ubuntu 24.04** 以及尽量多的 deb 系发行版（Ubuntu 20.04+ / Debian 10+） | 单一通用 deb：`Architecture: all`，纯 Python + 静态网页，无 glibc/编译依赖 |
| `beacondeck-<版本>-linux-any.tar.gz` | **其它 Linux**（Arch / NixOS / Rocky Linux / 等） | 通用便携（二进制）包：解压即用的运行目录 + `install.sh` / `uninstall.sh`（systemd 可选） |
| `SHA256SUMS.txt` | 全部用户 | 附件校验和 |

两类包由 **GitHub Actions** 在 tag 推送时构建；**不使用 Gitee 的构建能力**。**附件只发布在 GitHub Releases**；Gitee 同版本 Release 仅作为说明页存在，由工作流通过 Gitee API（需要仓库 Secret `GITEE_TOKEN`）创建/更新，正文首段注明「本页不提供附件，请前往 GitHub Release 下载」。若未配置 `GITEE_TOKEN`，该步骤输出 warning 并跳过（不使工作流失败），Gitee 页面需手动补建或在配置 token 后重跑。

## 2. 产物命名与版本

- 版本来源：`argbd/argbd.py` 中的 `VERSION = "x.y.z"`；发布 tag 为 `vx.y.z`。
- 产物：
  - `dist/beacondeck_<VERSION>_all.deb`
  - `dist/beacondeck-<VERSION>-linux-any.tar.gz`
  - `dist/SHA256SUMS.txt`
- 本地构建：

```bash
bash packaging/build-deb.sh          # 需要 dpkg-deb（Ubuntu/Debian 自带）
bash packaging/build-portable.sh     # 需要 tar / gzip
```

## 3. 通用 Debian 包（`.deb`）

### 3.1 为什么一套 deb 能兼容尽量多的 deb 系系统

- **纯数据 + 纯 Python**：`argbd.py / effects.py / hw.py` 仅使用 Python 标准库（Python ≥ 3.7），网页是静态 HTML/CSS/JS，没有需编译的 `.so`、不链接 glibc，不依赖发行版版本特定的库 → 声明 **`Architecture: all`**，同一份包可在 amd64/arm64 等任意架构安装（只要系统有 `python3 ≥ 3.7`，但实际硬件仅 x86 主板支持）。
- 依赖尽量少：`Depends: python3 (>= 3.7)`；`Suggests: systemd`（不强制安装 systemd，容器/非 systemd 环境也可完成文件安装）。
- 压缩/格式：使用 `dpkg-deb --root-owner-group --build`（Debian 数据包 2.0 格式，xz 压缩），兼容 Debian 9+/Ubuntu 18.04+ 的 dpkg。
- 兼容范围：**Ubuntu 20.04 / 22.04 / 24.04 / 26.04、Debian 10 / 11 / 12** 以及基于它们的 deb 衍生版（Mint、Pop!_OS、Kali 等，只要 Python ≥ 3.7）；**Ubuntu 18.04（Python 3.6）不支持**（apt 的依赖检查会直接阻止安装）。

### 3.2 包内容（安装后路径）

| 路径 | 内容 |
|---|---|
| `/opt/stc-argb/argbd.py` `effects.py` `hw.py` | 守护进程源码 |
| `/opt/stc-argb/web/` | 网页控制台（index.html / style.css / app.js） |
| `/opt/stc-argb/README.md` `LICENSE` `STC-ARGB-notes.md` `docs/` | 文档与演示素材（离线可读） |
| `/opt/stc-argb/config.example.json` | 配置样例（postinst 用它创建 `/etc/stc-argb/config.json`） |
| `/usr/lib/systemd/system/stc-argb-daemon.service` | systemd 单元（`ExecStart=/usr/bin/python3 -u /opt/stc-argb/argbd.py --config /etc/stc-argb/config.json`，`StateDirectory=stc-argb`） |
| `/usr/share/doc/beacondeck/` | `README.md` / `copyright` / `config.example.json` |
| `/etc/stc-argb/config.json` | 首次安装时由 postinst 从 `/opt/stc-argb/config.example.json` 复制（不随包覆盖） |
| `/var/lib/stc-argb/state.json` | 运行后持久化状态（`StateDirectory` 自动创建目录） |

`DEBIAN/` 维护脚本：

| 脚本 | 行为 |
|---|---|
| `postinst configure` | 创建 `/var/lib/stc-argb`；若 `/etc/stc-argb/config.json` 不存在则从 `/opt/stc-argb/config.example.json` 复制；若运行着 systemd 则 `daemon-reload` → `enable` → `restart stc-argb-daemon.service` |
| `prerm remove` | 如存在 systemd：`stop` + `disable` 服务 |
| `postrm` | `daemon-reload`；`purge` 时删除 `/etc/stc-argb` 与 `/var/lib/stc-argb` |

> 兼容性经验：Ubuntu 的官方容器镜像在 `/etc/dpkg/dpkg.cfg.d/excludes` 中通过 `path-exclude=/usr/share/doc/*` 丢弃了除 copyright 外的文档文件。因此 postinst **不能**依赖 `/usr/share/doc/.../config.example.json`，已改为从 `/opt/stc-argb/config.example.json` 复制配置模板（见 `packaging/deb/postinst`）。

### 3.3 打包元数据（`packaging/deb/control.in`）

```
Package: beacondeck
Version: @VERSION@
Section: misc
Priority: optional
Architecture: all
Maintainer: BeaconDeck contributors <purplepalmdash@users.noreply.github.com>
Installed-Size: @INSTALLED_SIZE@
Depends: python3 (>= 3.7)
Suggests: systemd
Homepage: https://github.com/purplepalmdash/beacondeck
Description: Linux ARGB lighting daemon and web console for Lecoo 斗战者 锋7000
 ...
```

构建脚本 `packaging/build-deb.sh` 会生成临时暂存目录、替换 `@VERSION@` / `@INSTALLED_SIZE@`、生成 `DEBIAN/md5sums`，并以 `--root-owner-group` 构建，无需 `fakeroot`。

### 3.4 用户安装与卸载

```bash
sudo apt install ./beacondeck_1.0.0_all.deb
# 服务随 systemd 启动并开机自启；浏览器 http://<主机IP>:26666/
sudo apt remove beacondeck      # 卸载程序，保留 /etc 与 /var/lib
sudo apt purge beacondeck       # 同时删除 /etc/stc-argb 与 /var/lib/stc-argb
```

## 4. 通用便携（二进制）包（`linux-any.tar.gz`）

面向 Arch Linux / NixOS / Rocky Linux 等非 deb 系统。它不是编译后的 ELF，而是**无需构建、解压即用的完整运行包 + 安装脚本**（常被称为 portable / binary tarball）：

```
beacondeck-<版本>/
├── install.sh                # 安装/注册 systemd（可选启动）
├── uninstall.sh              # 卸载（--purge 清配置与状态）
├── config.example.json
├── README.md  LICENSE  STC-ARGB-notes.md  docs/
├── opt/stc-argb/             # argbd.py effects.py hw.py web/ config.example.json
└── systemd/stc-argb-daemon.service
```

`install.sh` 行为：
1. 校验 root 与 `python3 ≥ 3.7`；
2. 拷贝程序到 `/opt/stc-argb`，创建 `/etc/stc-argb/config.json`（已存在则保留）与 `/var/lib/stc-argb`；
3. 若 `/run/systemd/system` 存在且 `systemctl` 可用：安装 unit 到 `/usr/lib/systemd/system/`，`daemon-reload`、`enable`，并在非 `--no-start` 时 `restart`；
4. 否则（容器、NixOS 等无 systemd/只读根）：打印手动启动命令；
   - NixOS 手动运行：
     `sudo python3 <解压目录>/opt/stc-argb/argbd.py --config <解压目录>/config.example.json --state-file /var/lib/beacondeck-state.json`
   - 也可以把 `systemd/stc-argb-daemon.service` 改写成自己的 NixOS `systemd.services` 配置。

`uninstall.sh`：停止/禁用服务（若存在）、删 unit 与 `/opt/stc-argb`；`--purge` 同时删 `/etc/stc-argb`、`/var/lib/stc-argb`。

## 5. GitHub Actions 工作流（`.github/workflows/release.yml`）

触发条件：推送 `v*` tag。权限：`contents: write`。

```text
job build (ubuntu-24.04)
  checkout → 读取 ${GITHUB_REF_NAME#v} 作为版本
  → python3 argbd/tests/test_effects.py（18 项单元测试）
  → packaging/build-deb.sh
  → packaging/build-portable.sh
  → 生成 SHA256SUMS.txt
  → dpkg-deb --info / tar tzf 自检
  → actions/upload-artifact: release-assets
        │
        ▼
job github-release (needs: build)
  download artifact → python3 scripts/release_notes.py 生成 release-body.md
  → gh release create/edit + upload dist/*（beacondeck_*_all.deb、*-linux-any.tar.gz、SHA256SUMS.txt）
        │
        ▼
job gitee-release-note (needs: build, github-release; 仅当前两者成功)
  checkout(fetch-depth: 0)
  → 若 GITEE_TOKEN 已配置：python3 scripts/sync_gitee_release.py --note-only --push-tag
  → 未配置：::warning:: 跳过，不失败
  （只创建/更新 Gitee Release 说明页，不上传任何附件）
```

说明：
- 仅使用 GitHub Actions 构建并托管附件；Gitee **只建同版本 Release 说明页**，不放附件。
- 可选 GitHub 仓库 Secret：`GITEE_TOKEN`（Gitee 私人令牌，具备仓库/Release 写权限）。未配置时该 job 只打 warning 并跳过，整个工作流仍为成功。
- 工作流只在 tag 触发；重跑可在 Actions 页面操作。

## 6. Gitee 说明页逻辑（`scripts/sync_gitee_release.py --note-only`）

按最新要求：**不再向 Gitee 同步附件**；Gitee 只保留同版本 Release 说明页，页面直接注明去 GitHub 取包。

1. `--push-tag`：用 `GITEE_TOKEN` 通过 HTTPS 把当前 tag 推到 `gitee.com:dash1218/beacondeck`（日志中 token 打码，best-effort）。
2. 查询该 tag 是否已有 Gitee Release：无则 `POST /repos/{owner}/{repo}/releases` 创建；有则 `PATCH` 更新标题/正文。
3. 正文首段为固定提示：
   > 📦 **本页仅提供版本说明，不提供安装包附件。**
   > 请前往 GitHub Release 下载本版本的全部安装包（`.deb` / 便携包 / `SHA256SUMS.txt`）：<GitHub Release URL>
   后面附标准版本说明（`scripts/release_notes.py`）。
4. 不调用附件上传 API；`--files` 上传路径仍保留在脚本中作为备选（`--note-only` 不启用）。
5. 若 **未配置 `GITEE_TOKEN`**：工作流对应步骤输出 warning 并跳过（退出 0），不会使整个 Release 工作流失败；此时 Gitee 上没有自动生成的说明页。
6. 若 token 有效但创建/更新 Release 失败（如权限不足）：脚本报错并以退出码 2 结束，日志中 token 已打码。

> Gitee 限制回顾：附件单文件 ≤ 100 MB、单仓库总计 ≤ 1 GiB；本项目产物约 6 MB。既然已决定不在 Gitee 放附件，这些限制不再影响发布。

## 7. 本地验证记录（2026-12-24）

**构建：** 在 Ubuntu 24.04 本机执行 `build-deb.sh` / `build-portable.sh` 成功：
- `beacondeck_1.0.0_all.deb`：约 3.1 MB（含 `docs/` 与演示素材）；
- `beacondeck-1.0.0-linux-any.tar.gz`：约 3.1 MB。

**deb 安装兼容性（Docker 容器，均使用真实镜像，`apt install ./beacondeck_1.0.0_all.deb`）：**

| 系统镜像 | 系统自带/安装的 Python | 安装结果 | 安装后启动检查 |
|---|---|---|---|
| ubuntu:24.04 | 3.12.3（apt 安装） | `install ok installed 1.0.0 all` | `/etc/stc-argb/config.json` 已生成；运行 `argbd.py` 后 `/api/health` ok、`/api/state` effect=off（容器无 `/dev/i2c-2`，connected=false 属预期）；页面 title 正确 |
| ubuntu:22.04 | 3.10.12 | 同上 | 同上 |
| ubuntu:20.04 | 3.8.10 | 同上 | 同上 |
| debian:bookworm-slim | 3.11.2 | 同上 | 同上 |

**便携包安装测试（rockylinux:9，Python 3.9.18，容器无 systemd）：**
- 解压后 `sudo ./install.sh` 成功安装 `/opt/stc-argb`、`/etc/stc-argb/config.json`，并打印无 systemd 时的手动启动命令；
- 手动运行 `argbd.py` 后 `/api/health` ok；
- `./uninstall.sh --purge` 成功删除 `/opt/stc-argb` 等文件（保留说明符合预期）。

**其它验证：**
- `dpkg-deb --info/-c`、`dpkg-deb -e` 检查 control、maintainer scripts 与文件列表无异常；
- `sh -n` / `bash -n` 检查所有安装/维护/构建脚本语法通过；
- 对 `argbd/*.py` 用 `ast.parse(feature_version=(3,7/3,8/3,9))` 做语法兼容性检查通过（支持 Python ≥ 3.7）；
- 原始录屏中的私网地址已通过裁剪浏览器 UI 去除，原始 `lights-*.mp4` 被 `.gitignore` 排除，不进入仓库。

**GitHub Actions 实际运行（2026-12-24）：**
- 首版 run `51484495394`（tag `v1.0.0`）：`build` 成功（单元测试 18/18、deb 与便携包构建、SHA256SUMS），`github-release` 成功（Release `v1.0.0 · 锋火台 BeaconDeck` 含 3 个附件）；`sync-gitee`（附件同步）因当时 GitHub 仓库未配置 `GITEE_TOKEN` 而失败，随后按用户要求改为 **Gitee 仅说明页（不上传附件）** 方案。
- 用户配置 Repository secret `GITEE_TOKEN` 后，最终 run `51487849315`（tag `v1.0.0` @ `312416c`）：`build` / `github-release` / `gitee-release-note` **全部成功**：
  - GitHub Release：`https://github.com/purplepalmdash/beacondeck/releases/tag/v1.0.0`（`beacondeck_1.0.0_all.deb` ≈ 3.17 MB、`beacondeck-1.0.0-linux-any.tar.gz` ≈ 3.24 MB、`SHA256SUMS.txt`）；
  - Gitee Release（id `1504210`）：`https://gitee.com/dash1218/beacondeck/releases/tag/v1.0.0`，附件数为 0，正文首段为“本页仅提供版本说明，不提供安装包附件，请前往 GitHub Release 下载……”。
- 未配置 `GITEE_TOKEN` 时工作流只打 warning 并跳过 Gitee 步骤，不会让整个发布失败（已在 run `51486054741` 验证）。

**未验证（需真机）：**
- 真实 Ubuntu 24.04 桌面（含 systemd）上 `apt install` 后服务的自动 enable/启动 —— 依赖 postinst 的 systemd 分支（`/run/systemd/system`），容器中无 systemd 已跳过该分支，将在真机安装时确认；
- 物理机安装 deb 后实际控灯的回归（协议与帧已在开发阶段实测，打包只改分发方式）。

## 8. 发布新版本 checklist

1. 修改 `argbd/argbd.py` 的 `VERSION`（如 `1.0.1`）并更新相关文档/截图；
2. 提交并推送 `main` 到 GitHub 与 Gitee：
   `git push github main && git push gitee main`
3. 创建并推送 tag：`git tag -a v1.0.1 -m "v1.0.1" && git push github v1.0.1 && git push gitee v1.0.1`
4. GitHub Actions `Release` 工作流自动运行：构建 → GitHub Release → Gitee 同步；
5. Gitee 说明页：若配置了仓库 Secret `GITEE_TOKEN`，`gitee-release-note` 自动创建/更新说明页（不含附件）；未配置则跳过，可在 Gitee 网页手动创建同版本发行版并注明“请前往 GitHub Release 下载”。
6. 检查两个 Release 页面附件与 `SHA256SUMS.txt` 一致。

## 9. 常见问题

- **Gitee 没出现 Release 说明页**：未配置 `GITEE_TOKEN`；在 GitHub repo → Settings → Secrets and variables → Actions 添加同名 Secret 后重跑工作流，或在 Gitee 网页手动创建 v1.0.0 发行版并填写去 GitHub 下载的提示。
- **`apt install` 报缺 python3 / 版本太老**：Ubuntu 18.04 为 Python 3.6，不在支持范围；请升级系统或使用源码/便携包并安装 Python ≥ 3.7。
- **deb 安装后容器里没有 systemd 服务**：容器中 `/run/systemd/system` 不存在，postinst 跳过 systemctl；直接 `python3 /opt/stc-argb/argbd.py --config /etc/stc-argb/config.json` 运行即可。
- **Gitee 附件上传超限/失败**：当前产物远小于 100 MB 限制；若未来文档/素材变大导致超限，脚本会自动把 Gitee Release 正文改为“请前往 GitHub 下载”。

> AI生成
