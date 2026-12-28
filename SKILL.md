---
name: adbd
description: "V2.2.0 · ADBD / AltDusB 设备接入规范：让任意 agent 通过 adbd CLI 把无线调试设备连上——上游给了接入目标 `T`（如 `E` 的 `local_bind`）就 `adbd connect --target T` 直接连（不读档、不写存档）；否则优先 adbd connect 读档直连；无档 adbd status 查状态，没连再向用户要 altdb WebUI 配对提示词/截图（IP、端口、6 位配对码、连接端口），adbd pair 选可达地址完成 adb pair + adb connect，并由 CLI 把接入凭据（ADB 密钥与连接地址）落盘到专属目录，成功后告知用户。只负责接入，连接成功后仅告知用户，不擅自执行任何设备操作，重启设备/系统等危险或改动性操作必须先征得用户明确同意；不用于其他 adb 操作。触发词：Adbd、ADBD、altdb、AltDusB、ADB 接入、连接 ADBD、altdb 无线调试接入、AI 接入提示词、adb 无线调试配对、配对电脑、adb 连手机。"
metadata:
  version: "2.2.0"
  category: "workflow"
  tags: "adb, altdb, AltDusB, pairing, credential"
  owner: "ElegantGeek"
---

# Adbd

`D` = `~/.adbd/`（ADBD 专属目录，权限 700）：存档 `D/connection.json`，密钥 `D/keys/adbkey` + `D/keys/adbkey.pub`；接入动作走 `adbd` CLI（源码仓库 `cli/adbd`，安装到 PATH；PATH 无 `adbd` → 告知用户安装）；exit 4 的补连用 `adb connect` + `adbd save`。

## 流程

1. **连上**：有上游给的接入目标 `T`（如 `E` 的 `local_bind`）→ `adbd connect --target T`（不读档、不写存档）；没有 → `adbd connect` 读档。出口：exit 0 → 第 6 步；exit 5 → 告知环境缺 adb 并停等；带 `T` 而 exit 2 → 报 `T` 不可达并停等，exit 4 → 报 `T` 格式非法并停等；无 `T` 而 exit 1（无档）/ exit 2（不可达）→ 第 2 步。
2. **查状态**：`adbd status`。出口：exit 0（已有 device）→ 第 5 步；exit 1（无 device）→ 第 3 步；exit 5 → 告知环境缺 adb 并停等。
3. **取料**：优先向用户要 WebUI 配对面板「复制给 AI」的提示词文本（`配对：adb pair …` / `连接：adb connect …` 成对，多组按序；只有配对行也算可取，第 4 步先配对再要连接地址）。无文本 → 要截图或 IP、配对端口、6 位配对码、连接端口。配对码保留前导零、5 分钟内用掉、期间别重启隧道；过期让用户重复制，不猜码。出口：拿到提示词（含仅配对行）或四项地址齐 → 第 4 步；缺项或截图不清 → 追要并停等。
4. **选路配对**：提示词 → `adbd pair "<提示词文本>"`；只有地址/端口/码 → `adbd pair --host H --pair-port P --code C [--connect-port CP]`。出口：exit 0 → 第 6 步（CLI 已存凭据）；exit 2 → 地址不可达，告知用户并停等新地址或新提示词（不改网络、不建转发）；exit 3 → 全部组失败，回第 3 步重新取料；exit 4 → 向用户要连接地址（`IP:端口`），拿到后 `adb connect <IP>:<端口>` → `adb devices` 见 `device` → `adbd save --host <IP> --port <端口> --serial <设备地址>` → 第 6 步，连接失败 → 回第 3 步重新取料；exit 5 → 告知环境缺 adb 并停等。
5. **存凭据**：`adbd pair` 成功已由 CLI 自动存档；若第 2 步直接见已有 `device`，用 `adbd save --host <IP> --port <端口> --serial <设备地址>` 保存当前连接。出口：已存档 → 第 6 步。
6. **回报**：告诉用户已连接成功（设备地址）；读档 / 配对来的加一句「凭据已存档，下次可直接重连」，`--target` 没写存档就不说。出口：已告知用户，流程结束。

## 红线

- 只负责接入：连接成功后立即结束，不执行任何其他 adb 或设备操作；危险或改动性操作（含 `adb reboot`、重启设备/系统、关机、清数据、安装/卸载、改设置、删文件等）擅自一律不做，用户另行要求时必须先说明影响并询问确认。
- 上游给了 `T` 就用 `T`，别用旧档端口（转发端口会变）；`--target` 不写存档，要长期复用再 `adbd save`。
- 不保存 6 位配对码；`D` 权限 700、密钥文件 600，不写日志、不外发；不猜连接端口或配对码。
- 无关请求不受此限。