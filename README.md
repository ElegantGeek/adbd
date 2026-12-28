# adbd

ADBD / AltDusB 无线 ADB 接入用的薄 CLI：只做接入（查状态、读档重连、配对、存凭据），不执行其他 adb / 设备操作。

- Python 3 单文件，仅标准库：`cli/adbd`
- 存档目录 `D = ~/.adbd/`（权限 700），密钥 `D/keys/adbkey`、`D/keys/adbkey.pub`（权限 600），连接存档 `D/connection.json`
- 不保存 6 位配对码；不覆盖 `~/.android/adbkey*` 已有且不同的 key

## 安装

```sh
install -Dm755 cli/adbd ~/.local/bin/adbd   # 确保 ~/.local/bin 在 PATH 中
# 或
ln -sf "$(pwd)/cli/adbd" ~/.local/bin/adbd
```

`adb` 查找顺序：`PATH` → `$ANDROID_HOME/platform-tools/adb` → `$ANDROID_SDK_ROOT/platform-tools/adb` → `~/android-sdk/platform-tools/adb`、`~/Android/Sdk/platform-tools/adb`、`~/android/sdk/platform-tools/adb`、`~/Library/Android/sdk/platform-tools/adb`、`~/sdk/platform-tools/adb`。找不到时 exit 5。

## 用法

所有命令默认输出单行 `key=value`（如 `status=connected serial=192.168.1.5:5555`），加 `--json` 输出单行 JSON 对象。成功/失败均写 stdout，退出码见下表。

```sh
# 查状态：adb devices 是否已有 device
adbd status [--json]

# 读档重连：~/.adbd/connection.json -> 缺 key 时从 ~/.adbd/keys 恢复 -> adb connect -> adb devices
adbd connect [--json]

# 直接接入上游给的地址（不读档、不写存档；不可达 exit 2、参数非法 exit 4）
adbd connect --target 127.0.0.1:25600 [--json]

# 解析 altdb「复制给 AI」提示词文本（支持多组/乱序/仅配对行）
adbd pair "配对：adb pair 192.168.1.5:37001 123456
连接：adb connect 192.168.1.5:37002" [--json]

# 或直接给参数（配对码按字符串传，保留前导零；--connect-port 可缺）
adbd pair --host 192.168.1.5 --pair-port 37001 --code 012345 --connect-port 37002 [--json]

# 只存凭据（不接收、不保存配对码）
adbd save --host 192.168.1.5 --port 37002 --serial 192.168.1.5:37002 [--json]
```

### `pair` 行为

1. 解析文本（`adb pair <host:port> <6位码>` / `adb connect <host:port>`，按序号或出现顺序配对；只有配对行也算可取；缺码/非 6 位码的行忽略）。
2. 按组用 socket 测本机到配对地址的 TCP 连通，依次尝试可达组；全不可达 exit 2。
3. `adb pair <host>:<配对端口> <码>` → `adb connect <host>:<连接端口>` → `adb devices`。
4. 见到 device 后存凭据（`D` 700、`keys` 600、`connection.json` 含 `host`/`port`/`serial`/`updated_at`）→ exit 0。
5. 只有配对行：`adb pair` 成功后输出 `status=need_connect_addr host=<h> pair_port=<p>`，exit 4（不猜连接端口）。
6. 可达组全部配对/连接失败 → exit 3。

### 输出示例

| 场景 | 默认输出 | `--json` |
|---|---|---|
| 在线 | `status=connected serial=192.168.1.5:5555` | `{"serial":"192.168.1.5:5555","status":"connected"}` |
| 离线 | `status=disconnected` | `{"status":"disconnected"}` |
| 缺连接地址 | `status=need_connect_addr host=192.168.1.5 pair_port=37001` | `{"host":"192.168.1.5","pair_port":37001,"status":"need_connect_addr"}` |
| 出错 | `status=error error=unreachable` | `{"error":"unreachable","status":"error"}` |

常见 `error` 值：`no_adb`、`no_connection`、`unreachable`、`pair_failed`、`no_pair_info`、`bad_args`。

## Exit code

| code | 含义 |
|---|---|
| 0 | 成功（见 device / 凭据已保存） |
| 1 | 无存档（`connect` 缺 `connection.json`）/ 无 device（`status`） |
| 2 | 地址不可达（TCP 不通或 connect 后未见 device） |
| 3 | 配对/连接失败（可达组用尽）或文本中无有效配对信息 |
| 4 | 需要用户补充信息（仅配对行缺连接地址；或参数缺失/非法） |
| 5 | 环境缺 `adb` |

## 测试

```sh
python3 -m unittest discover -s tests -v
# 或
python3 tests/test_adbd.py
```

测试使用临时 `HOME` 与 fake adb 脚本，不会读写真实的 `~/.adbd/` 或 `~/.android/`。