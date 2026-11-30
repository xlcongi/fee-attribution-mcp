# AGENTS.md — fee-attribution-mcp 项目规则

给接手本项目的任何会话（人或其他 Agent）看的操作约束。**每一条都来自实际踩过的坑，不是风格偏好。**

## 这是什么

DeepSeek Harness 插件（MCP）：把 A 股成交记录的费用逐笔拆开算，并按券商交割单对账。
npm 包名 `fee-attribution-mcp`，Python 逻辑在 `python/fee_attribution/`，通过 `cordis.patch.yml` 以 stdio MCP 挂载。

## 费率口径（权威，禁止更改默认值）

来源：`D:\trae_projects\smart_quant\config\fees.json` / 国泰海通费率明细（2026-11-09）。

| 品种 | 佣金 | 最低 | 印花税（卖出） | 过户费 |
|---|---|---|---|---|
| A 股 | 万 1（0.00009999999） | **0 元** | 0.05% | 沪市 0.001% 双向；深市已含佣金 |
| ETF / LOF / 基金 | 万 1 | 0 元 | **免** | 沪市按 `transfer_on_etf_sh`（实盘预设 True）；深市已含佣金 |
| 债券 | 万 0.5 | 1 元 | — | — |
| 可转债 | 沪 万 0.5 / 深 万 2.5 | 1 元 | 免 | — |
| B 股 | 千 1.1854 | 5 港元/1 美元 | — | — |
| 北交所 / 股转 | 千 1.2 | 5 元 | — | — |
| 港股通 | 千 1.2 | 5 元 | — | — |

**禁止**默认使用「万 2.5、最低 5 元」。回测类输出必须声明是否含分红、是否扣印花税。
任何结论末尾必须写「不构成投资建议」。

## 目录结构

```
cordis.patch.yml           DSH 插件挂载配置（py -3 -c 启动，运行时定位包内 python/）
python/fee_attribution/    Python 源码副本（由 sync.ps1 从源码仓库同步，勿手改）
scripts/                   （无）
docs/DETAIL.md             插件详情页文案
locale/                    中英文标题与描述
.github/workflows/publish.yml  打 tag 自动发布的 CI
sync.ps1                   源码 → 副本同步（-Check 只比较）
preflight.ps1              发布前本地预检（必须通过才发版）
```

**`package.json` 的 `files` 白名单决定发布内容**：`sync.ps1` / `preflight.ps1` / `AGENTS.md` 不应入包。

## 发布流程（不要跳步）

```powershell
cd "E:\UserData\Documents\deepseek-harness\default-workspace\dsh-plugin-fee-attribution"
pwsh -File sync.ps1        # 1. 同步 Python 源码（改了 D:\ 的源码就必须跑）
pwsh -File preflight.ps1   # 2. 预检，退出码非 0 一律不许发
npm version patch          # 3. 升版本 + 提交 + 打 tag
git push --follow-tags     # 4. 推 tag，CI 自动发布
```

发布后核实：

```powershell
npm view fee-attribution-mcp dist-tags    # latest 应为新版本
```

不要手动 `npm publish`——OIDC 自动发布已跑通；手动发布只在 CI 故障时临时使用。

## CI 硬性约束（违反必失败）

| 约束 | 原因 |
|---|---|
| `node-version: '22'` + `npm install -g npm@11` | `npm@latest` 是 12.x，要求 Node `^22.22.2`，用 Node 20 会 `EBADENGINE` |
| **不要**在 `setup-node` 设 `registry-url` | 它会写 `_authToken=${NODE_AUTH_TOKEN}`，纯 OIDC 场景会走进空 token 分支 |
| `permissions: id-token: write` | npm Trusted Publishing（OIDC）的前提 |
| `package.json` 必须有 `repository` | `npm publish --provenance` 靠它核对来源，缺失直接拒绝发布 |
| 发布用 `--registry https://registry.npmjs.org` | 不依赖 `.npmrc` 推断 |
| tag 名为 `v<version>` 且与 `package.json` 一致 | 工作流第一步就校验，不一致直接失败 |

npm 侧对应配置（只需一次）：包 Settings → Trusted Publisher → GitHub Actions，
填 `xlcongi` / `fee-attribution-mcp` / `publish.yml`，**必须勾 `Allow npm publish`**（默认只允许 `npm stage publish`）。

## Python 源码是副本

`python/fee_attribution/` 是 `D:\trae_projects\smart_quant\fee_attribution` 的**副本**，CI 看不到你的 D 盘。

- 改逻辑只在源码仓库改，然后 `sync.ps1`
- 不同步就发版 = 线上跑旧代码（0.1.1 就这么发生过一次，靠 `preflight.ps1` 才发现）
- 改完先跑源码自带测试：`cd D:\trae_projects\smart_quant; py -3 -m pytest fee_attribution\tests -q`
- 用真实 MCP 握手验证接口没变（`fee_calc` / `fee_audit` 各调一次）

## 网络与 GitHub 访问

本机 `github.com:443` 会被 DNS 污染（解析到 `198.51.44.x` 等错误 IP），HTTPS push 失败。
**已改用 SSH over 443**：

```
origin = ssh://git@ssh.github.com:443/xlcongi/fee-attribution-mcp.git
```

若再次失败，先测 `Test-NetConnection ssh.github.com -Port 443`；通就继续用 SSH，不要换回 HTTPS。
`api.github.com` 与 `codeload.github.com` 是通的，查 CI 状态、下 tarball 不受影响。

## 本地 DSH 插件与 npm 包的关系

- 本地 DSH 里装的是**软链**（`npm link` 式的本地目录），改源码立即生效，与 npm 发布无关
- 改了 `cordis.patch.yml` 需要重启 DSH（或重装插件）才生效
- 启动命令用 `py`（`C:\Windows\py.exe`），因为 PATH 里的 `python` 是 `.cmd` 包装脚本，直接 spawn 会 `Connection closed`

## 发布后的两件事

1. **等 1–5 分钟再判断**：CI 变绿后 registry 可能仍返回 404（CDN 传播 / 暂存），
   `npm view fee-attribution-mcp@<version>` 或 `registry.npmjs.org/fee-attribution-mcp/<version>` 再确认一次。
   0.1.3 就出现过「CI 成功、registry 404、几分钟后正常」。
2. **跑一次干净安装验证**（真实用户路径，别只信本地软链）：

```powershell
# 把包装进空目录，用它自带的启动命令起 MCP 并调工具
py -3 <验证脚本>   # 见 _tmp/test_clean_install.py 的做法：
                  # npm install fee-attribution-mcp@<ver> → DSH_PROFILE_DIR 指向该目录 →
                  # 用 cordis.patch.yml 里的 -c 代码起 stdio → list_tools + fee_calc + fee_audit
```

判据：`tools=['fee_calc','fee_audit']`，`fee_calc` 与本地一致，`fee_audit` 笔数正确。

> 注意：验证脚本里的 `DSH_PROFILE_DIR` 必须指向临时目录，且该目录里确实装上了包；
> 否则启动脚本会回退到 `~/.dsh/profiles/*`，测到的是本机已装版本，等于没测。

## 缺依赖时的行为

启动脚本会先 `import mcp`，失败时输出一行可读提示并退出：

```
fee-attribution-mcp: missing dependency 'mcp'. Install it with: py -3 -m pip install mcp
```

（早期版本直接抛 `ModuleNotFoundError` traceback，DSH 侧只显示 `Connection closed`，用户无从排查。）

## 改动前的检查清单

1. 费率是否仍与上面表格一致（尤其最低佣金 0、ETF 免印花税）
2. 是否新增了会破坏 MCP 工具签名的改动
3. `package.json` 的 `files` 是否把新文件纳入/排除正确
4. `preflight.ps1` 是否通过
5. 结论是否带「不构成投资建议」
