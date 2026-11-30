# fee-attribution-mcp

[![publish](https://github.com/xlcongi/fee-attribution-mcp/actions/workflows/publish.yml/badge.svg)](https://github.com/xlcongi/fee-attribution-mcp/actions/workflows/publish.yml)
[![npm](https://img.shields.io/npm/v/fee-attribution-mcp.svg)](https://www.npmjs.com/package/fee-attribution-mcp)
[![license](https://img.shields.io/npm/l/fee-attribution-mcp.svg)](LICENSE)

A DeepSeek Harness plugin (MCP) that decomposes A-share trading costs fill by fill and
reconciles them against your broker's statement.

[中文说明](README.md)

![fee reconciliation example](https://raw.githubusercontent.com/xlcongi/fee-attribution-mcp/main/docs/preview.png)

*Sample data. Not investment advice.*

## Why

Most backtest tools default to "0.03% commission, 5 CNY minimum". Retail brokerages in China
usually charge something else — often 0.01% with no minimum. Add the ambiguity of whether the
Shanghai transfer fee is double-charged, or whether an ETF is exempt from stamp duty, and the
cost model silently drifts from reality.

This plugin does the arithmetic the way your broker actually does it, then shows you where your
assumptions and the statement disagree.

## Two tools

| Tool | What it does |
|---|---|
| `fee_calc` | One fill: code / side / price / qty → commission, stamp duty, transfer fee, total |
| `fee_audit` | Import a settlement CSV → per-fill breakdown, summary, and a diff list against what you actually paid |

## Example

Input — one settlement row per line (Chinese or English column names both work):

```csv
trade_date,code,side,price,qty,commission,stamp,transfer
2026-11-28,600519,sell,1450.00,100,43.50,72.50,1.45
```

Call:

```text
fee_calc(code="600519", side="sell", price=1450, qty=100, preset="user")
→ commission 14.50 | stamp 72.50 | transfer 1.45 | total 88.45
```

```text
fee_audit(csv_path="D:\\statement.csv", preset="user")
→ 4 fills, expected 95.31 vs actual 133.37, 3 mismatches listed with the delta per fill
```

## Fee model

`preset="user"` (default) — 0.01% commission, no minimum; 0.05% stamp duty on stock sells only
(ETFs, LOFs and funds exempt); 0.001% Shanghai transfer fee both ways, Shenzhen transfer fee
included in the commission.

`preset="default"` — 0.03% commission with a 5 CNY minimum, for comparison with tools that use
the public convention.

Convertible bonds: 0.005% Shanghai / 0.025% Shenzhen, 1 CNY minimum. Bonds: 0.005%, 1 CNY minimum.

## Install

```bat
py -3 -m pip install mcp
npm i -g fee-attribution-mcp
```

Then add the plugin in DeepSeek Harness (package name `fee-attribution-mcp`).

Requires Windows and Python 3.10+ (`py` launcher). The bundled Python sources ship inside the
package, so there is nothing else to install.

## Limitations

- Windows only — the launcher uses the `py` shim
- Beijing Stock Exchange and B-shares are not modelled; the tool returns `supported: false`
  instead of silently applying A-share rates
- No market data, no strategy backtesting

> Not investment advice. Fees follow your broker's statement. Everything runs locally; no trading
> data leaves your machine.
