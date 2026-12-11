# tokens-qoder-model-rename

[English](README.md) | 中文

在 `tokens submit` 上传之前，把 Qoder 的"路由槽位"模型 id（`dfmodel`、
`mmodel_latest`、`auto` …）替换成 Qoder 客户端里显示的模型名称
（`DeepSeek-Flash`、`MiniMax-M4`、`Auto` …）。

一个很小的本地代理，通过 tokens 官方支持的 `TOKENS_API_URL` 环境变量接入，
不 fork、不 patch、不重新编译 tokens CLI。

> 与 Qoder 官方及 tokens 项目均无关联。

## 为什么需要它

Qoder 的托管模型在本地会话记录里，记录的是**路由槽位 id**，而不是厂商的
真实模型 id。tokens CLI 故意原样保留这些 id：一个槽位既不对应固定厂商，
也不对应固定价格，所以它不会映射到任何价格表，费用就一直是"未知"
（`$0.00`）。结果上传后的个人主页显示的是 `dfmodel`，而不是
`DeepSeek-Flash`。

Qoder 桌面端内置了一份"槽位 → 显示名"的目录。本项目只是在上传时，于你
自己的机器上套用这份目录。

## 工作方式

```
tokens submit / tokens serve
        │  TOKENS_API_URL=http://127.0.0.1:8787
        ▼
tokens-model-rename.py  (本地代理)
        │  仅重写 client=="qoder" 的 modelId，并固定 providerId=qoder
        ▼
https://tokens.ci/api/submit
```

- 只检查 `POST /api/submit` 的请求体。
- 只修改 `client` 为 `qoder` 且 `modelId` 命中映射表的条目；同时把它们
  的 `providerId` 固定为 `qoder`。
- 其余内容原样转发，包括 `Authorization` 头和其他客户端（harness）的条目。
- 顶层 `summary.models` 有意**不改**：里面可能混有其他 harness 使用的
  通用 id（如 `auto`、`fast`、`lite`），改名会污染别人的数据。

## 它不做什么

- 不重新计算 token 数和费用。费用仍是 CLI 上报的值（Qoder 托管槽位通常
  是 `$0.00`）。
- 不回填历史，只有之后的上传才会用新名字。
- 不修改本地报表、缓存或去重键。`tokens` 在本地依旧显示槽位 id。
- 映射结果是**显示名**，不是厂商 API 模型 id。Qoder 可能在不同版本间
  把某个槽位背后的真实模型换掉。

## 仓库结构

| 路径 | 作用 |
|---|---|
| `tokens-model-rename.py` | 本地代理，重写 `POST /api/submit`。 |
| `tokens-renamed` | 手动入口：必要时启动代理，然后执行 `tokens`。 |
| `tokens-serve-renamed` | 定时入口：等待代理就绪，然后执行 `tokens serve`。 |
| `config/model-rename.example.json` | 槽位 → 显示名的映射，以及要固定的 provider id。 |
| `launchd/ci.tokens.model-rename.plist.example` | 代理的 macOS LaunchAgent 模板。 |
| `launchd/sh.brew.tokens.plist.example` | Homebrew `tokens serve` 服务的 LaunchAgent 模板。 |

## 环境要求

- 已安装并登录 [tokens](https://github.com/missuo/tokens)
  （`tokens --version`、`tokens whoami`）。
- Python 3.8+。
- 转发 HTTPS 需要 `certifi`（`python3 -m pip install --user certifi`）。
  macOS 自带的 Framework Python 没有根证书。
- macOS 只在用 launchd 模板时需要；脚本本身是可移植的。

## 安装

```sh
git clone https://github.com/yulimfish/tokens-qoder-model-rename.git
cd tokens-qoder-model-rename
chmod +x tokens-renamed tokens-serve-renamed tokens-model-rename.py

mkdir -p ~/.config/tokens
cp config/model-rename.example.json ~/.config/tokens/model-rename.json

# 可选：把两个入口加到 PATH
mkdir -p ~/.local/bin
ln -sf "$PWD/tokens-renamed" ~/.local/bin/tokens-renamed
ln -sf "$PWD/tokens-serve-renamed" ~/.local/bin/tokens-serve-renamed
```

## 手动使用

先预览将要上传的内容（不联网）：

```sh
tokens submit --dry-run --json -c qoder > /tmp/p.json
python3 tokens-model-rename.py --check /tmp/p.json
```

输出里应该能看到：qoder 条目的模型名已被替换，而 `summary.models`
保持原样。

通过代理真实上传：

```sh
tokens-renamed submit -c qoder --since 2026-12-11 --replace
```

`--replace` 很重要：它让服务端替换该日期范围内的 qoder 行。不加的话，
之前上传的槽位 id 行会和新名字共存，导致重复计数。

## 定时使用（macOS + Homebrew 服务）

把代理装成常驻（`KeepAlive`）LaunchAgent：

```sh
PY=$(command -v python3)
LOG="$HOME/Library/Logs/tokens-model-rename.log"
mkdir -p "$(dirname "$LOG")" ~/Library/LaunchAgents

sed -e "s#__PYTHON3__#$PY#" \
    -e "s#__SCRIPT_DIR__#$PWD#" \
    -e "s#__LOG__#$LOG#" \
    launchd/ci.tokens.model-rename.plist.example \
  > ~/Library/LaunchAgents/ci.tokens.model-rename.plist

launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/ci.tokens.model-rename.plist
```

把 `tokens serve` 服务改成走包装脚本：

```sh
sed -e "s#__SCRIPT_DIR__#$PWD#" \
    launchd/sh.brew.tokens.plist.example \
  > ~/Library/LaunchAgents/sh.brew.tokens.plist

launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/sh.brew.tokens.plist 2>/dev/null || true
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/sh.brew.tokens.plist
```

> `brew services restart tokens`、`brew upgrade tokens` 会用 formula 重新
> 生成 `sh.brew.tokens.plist`，把命令恢复成原始的 `tokens serve`。
> 发生这种情况后，重新执行上面最后两条命令即可。

如果你用的是 `tokens autosubmit enable` 而不是 Homebrew 服务，那么它的
`ci.tokens.autosubmit` 任务同样需要在环境里带上 `TOKENS_API_URL`，或者
改用一个会设置它的包装脚本。

## 配置

`~/.config/tokens/model-rename.json`：

```json
{
  "providerId": "qoder",
  "rename": {
    "dfmodel": "DeepSeek-Flash",
    "mmodel_latest": "MiniMax-M4"
  }
}
```

- 匹配是整串、精确、大小写不敏感的。
- `providerId` 会写到每个被改名的条目上。保持 `qoder`，才能和官方 Qoder
  客户端上报的行一致。
- 未命中的槽位保持原样；Qoder 新增槽位时在这里补一行。
- 随 Qoder CN 0.6.8 发布的完整槽位表见示例配置。

## 验证

```sh
curl -fsS http://127.0.0.1:8787/health        # {"ok":true}
tail -5 ~/Library/Logs/tokens-model-rename.log
tail -5 /opt/homebrew/var/log/tokens.log      # brew 服务日志
```

一次正常上传时，代理日志应类似：

```
rewrote 2 model refs: dfmodel->DeepSeek-Flash, dfmodel->DeepSeek-Flash
127.0.0.1 - "POST /api/submit HTTP/1.1" 200 -
```

查看服务端实际存了什么：

```sh
curl -sS https://tokens.ci/api/users/<username> \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["models"])'
```

## 排障

- **`upstream unreachable` / `CERTIFICATE_VERIFY_FAILED`** — Python 找不到
  根证书。给代理实际使用的那个解释器装 `certifi`（launchd 模板里用的是
  绝对路径的 `python3`）。
- **定时上传没走代理** — 检查 `tokens serve` 进程的环境：
  `ps eww -p <pid> | tr ' ' '\n' | grep TOKENS_API_URL`。为空说明 plist
  被重新生成了，重新套用包装脚本。
- **改的新名字没生效** — 用 `--replace` 重传对应日期范围。定时服务只做
  增量合并。
- **端口被占用** — `lsof -ti :8787`，结束残留进程后执行
  `launchctl kickstart -k gui/$(id -u)/ci.tokens.model-rename`。
- **某个模型没被改名** — 映射表里没有这个槽位的精确条目。对 dry-run
  产物跑一次 `--check` 对照即可。

## 卸载

```sh
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/ci.tokens.model-rename.plist
rm ~/Library/LaunchAgents/ci.tokens.model-rename.plist
```

把 `sh.brew.tokens.plist` 恢复成原始命令
（`/opt/homebrew/opt/tokens/bin/tokens serve`）并重新加载，或者让
`brew services restart tokens` 自动重新生成。

已经上传到服务端的改名数据会保留。想回到槽位 id，用空映射或还原后的
映射，对同一日期范围加 `--replace` 重传即可。
