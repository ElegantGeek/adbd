---
name: adbd
description: "V2.0.1 · ADBD / AltDusB 设备接入规范：让任意 agent 把无线调试设备连上——优先读 ADBD 专属目录存档直接重连；无存档再向用户要 altdb WebUI 配对提示词/截图（IP、端口、6 位配对码），选本机可达地址后 adb pair + adb connect；连接成功后把接入凭据（ADB 密钥与连接地址）落盘到专属目录并告知用户。只负责接入，连接成功后仅告知用户，不擅自执行任何设备操作，重启设备/系统等危险或改动性操作必须先征得用户明确同意；不用于其他 adb 操作。触发词：Adbd、ADBD、altdb、AltDusB、ADB 接入、连接 ADBD、altdb 无线调试接入、AI 接入提示词、adb 无线调试配对、配对电脑、adb 连手机。"
metadata:
  version: "2.0.1"
  category: "workflow"
  tags: "adb, altdb, AltDusB, pairing, credential"
  owner: "ElegantGeek"
---

# Adbd

`D` = `~/.adbd/`（ADBD 专属目录，权限 700）：存档 `D/connection.json`，密钥 `D/keys/adbkey` + `D/keys/adbkey.pub`。

## 流程

1. **读档重连**：有 `D/connection.json` → 默认目录缺 `adbkey*` 才从 `D/keys/` 复制（不覆盖已有不同 key）→ `adb connect <存档 host:port>` → `adb devices`。出口：见 `device` → 第 6 步；不通 → 第 2 步。
2. **查状态**：`adb devices`（PATH 无 `adb` 用环境里 Android SDK platform-tools 下的 `adb`）。出口：已有 `device` → 第 5 步；否则 → 第 3 步。
3. **取料**：优先向用户要 WebUI 配对面板「复制给 AI」的提示词文本（`配对：adb pair …` / `连接：adb connect …` 成对，多组按序；只有配对行也算可取，第 4 步先配对再要连接地址）。无文本 → 要截图或 IP、配对端口、6 位配对码、连接端口。配对码保留前导零、5 分钟内用掉、期间别重启隧道；过期让用户重复制，不猜码。出口：拿到提示词（含仅配对行）或四项地址齐 → 第 4 步；缺项或截图不清 → 追要并停等。
4. **选路配对**：按组测本机到 `adb pair` 地址的 TCP 连通，取首个通的一组；全不通 → 告知用户当前地址不可达并停等新地址或新提示词，本 skill 不改网络、不建转发。有连接行 → 依次 `adb pair <host>:<配对端口> <配对码>`（非交互带码）→ `adb connect <host>:<连接端口>` → `adb devices`。无连接行 → 先 `adb pair <host>:<配对端口> <配对码>`（非交互带码），成功后再向用户要连接地址（`IP:端口`）→ `adb connect <host>:<连接端口>` → `adb devices`；要不到连接地址 → 回第 3 步重新取料。出口：见 `device` → 第 5 步；失败 → 换下一组，过期或无组可换 → 回第 3 步重新取料。
5. **存凭据**：`mkdir -p D/keys && chmod 700 D`；确保 `~/.android/adbkey` / `adbkey.pub` 存在并复制到 `D/keys/`（文件 600）；写 `D/connection.json`：`host`、`port`、`serial`（`adb devices` 的设备地址）、`updated_at`。不存 6 位配对码。出口：凭据已落盘 → 第 6 步。
6. **回报**：告诉用户已连接成功（设备地址）且凭据已存档，下次可直接重连。出口：已告知用户，流程结束。

## 红线

- 只负责接入：连接成功后立即结束，不执行任何其他 adb 或设备操作；危险或改动性操作（含 `adb reboot`、重启设备/系统、关机、清数据、安装/卸载、改设置、删文件等）擅自一律不做，用户另行要求时必须先说明影响并询问确认。
- 不保存 6 位配对码；`D` 权限 700、密钥文件 600，不写日志、不外发。
- 无关请求不受此限。