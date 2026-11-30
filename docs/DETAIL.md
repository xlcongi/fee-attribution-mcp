# A股费用归因

给成交记录做费用体检：把一笔成交拆成佣金、印花税、过户费，再和券商交割单的实收金额逐笔对账。

## 两个工具

| 工具 | 用途 |
|---|---|
| `fee_calc` | 单笔试算：代码 / 方向 / 价格 / 数量 → 佣金、印花税、过户费、合计 |
| `fee_audit` | 导入交割 CSV：逐笔拆解 + 与实际对账，返回汇总、口径说明、差异明细（最多 20 笔） |

调用示例：

```text
fee_calc(code="600519", side="sell", price=100, qty=1000, preset="user")
fee_audit(csv_path="D:\\交割单.csv", preset="user")
```

## 费率口径

`preset="user"`（默认，个人实盘）：佣金万 1、最低 0 元；卖出印花税 0.05%（ETF/LOF/基金免）；
沪市过户费 0.001% 双向，深市已含佣金。

`preset="default"`：万三免五，仅用于与其他工具口径对齐。

禁止默认使用「万 2.5、最低 5 元」——那是券商默认费率，不是实盘费率。

## 安装

```bat
py -3 -m pip install mcp
npm i -g fee-attribution-mcp
```

然后在 DSH 的「插件」页添加插件（包名 `fee-attribution-mcp`）。
本地开发见仓库 README 的「本机开发」一节。

## 已知限制

- Windows only：启动依赖 `py` 启动器
- 北交所 / B 股未建模，会明确返回 `supported: false`，不静默按 A 股计算
- 不接行情，不做策略回测

> 非投资建议；费用以券商交割单为准。本地运行，不上传任何成交数据。
