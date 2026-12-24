#!/usr/bin/env python3
"""Render the Markdown body shared by the GitHub and Gitee releases."""
from __future__ import annotations

import argparse
import sys

GITHUB_REPO = "purplepalmdash/beacondeck"
GITEE_REPO = "dash1218/beacondeck"


def render(version: str, tag: str | None = None, github_url: str | None = None,
           gitee_url: str | None = None) -> str:
    tag = tag or ("v" + version)
    github_url = github_url or "https://github.com/%s/releases/tag/%s" % (GITHUB_REPO, tag)
    gitee_url = gitee_url or "https://gitee.com/%s/releases/tag/%s" % (GITEE_REPO, tag)
    return """锋火台 **BeaconDeck** v{v} — Lecoo 联想 斗战者 锋7000（LecooH810 / 铭瑄商科 H810M）主板 ARGB 灯效的 Linux 灯控台。

通过 I²C（0x43）驱动主板 STC 单片机（128 灯），网页设置开关、颜色与 9 种灯效；纯 Python（标准库）+ 静态网页，无编译依赖。

## 下载与安装

### 1. Debian / Ubuntu（通用 deb，推荐）
下载 `beacondeck_{v}_all.deb`：

```bash
sudo apt install ./beacondeck_{v}_all.deb
```

安装后服务默认启动并开机自启；浏览器打开 `http://<主机IP>:26666/`（本机 `http://127.0.0.1:26666/`）。

- `Architecture: all`，纯 Python（`Depends: python3 (>= 3.7)`），无 glibc/编译产物依赖；
- 同一个 deb 适用于 **Ubuntu 20.04 / 22.04 / 24.04 / 26.04、Debian 10 / 11 / 12** 等 deb 系发行版；
- Ubuntu 18.04（Python 3.6）不支持；
- 卸载：`sudo apt remove beacondeck`；连同配置/状态：`sudo apt purge beacondeck`。

### 2. 其他 Linux（Arch / NixOS / Rocky Linux 等）
下载 `beacondeck-{v}-linux-any.tar.gz`：

```bash
tar xzf beacondeck-{v}-linux-any.tar.gz
cd beacondeck-{v}
sudo ./install.sh
```

- 需要 Python ≥ 3.7；有 systemd 的发行版（Arch、Rocky 等）会自动注册并启用 `stc-argb-daemon.service`；
- 无 systemd 或只读根文件系统（如 NixOS）可不运行 install.sh，直接手动启动：
  `sudo python3 <解压目录>/opt/stc-argb/argbd.py --config <解压目录>/config.example.json --state-file /var/lib/beacondeck-state.json`
  （需 root 读写 `/dev/i2c-2`）；
- 卸载：`sudo ./uninstall.sh [--purge]`。

## 附件

| 文件 | 说明 |
|---|---|
| `beacondeck_{v}_all.deb` | 通用 Debian 包（Architecture: all，无编译依赖，python3 ≥ 3.7） |
| `beacondeck-{v}-linux-any.tar.gz` | 通用便携/二进制包（含 `install.sh` / `uninstall.sh`，systemd 可选） |
| `SHA256SUMS.txt` | 附件 SHA-256 校验和 |

## 说明

- 仅适用于 LecooH810 / Maxsun H810M 主板（STC ARGB MCU @ I2C 0x43，两段 64+64 灯）；
- 服务监听 26666 端口，无鉴权（HTTP 明文），请仅在可信内网使用；
- 音乐（Audio）与键闪（Input）暂未开放；智能（Smart）基于 CPU 使用率/温度。

## 链接

- GitHub Release（附件下载）：{gh}
- Gitee Release（仅版本说明页，不提供附件）：{gt}
""".format(v=version, gh=github_url, gt=gitee_url)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("version")
    ap.add_argument("--tag")
    ap.add_argument("--github-url")
    ap.add_argument("--gitee-url")
    args = ap.parse_args(argv)
    sys.stdout.write(render(args.version, args.tag, args.github_url, args.gitee_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())