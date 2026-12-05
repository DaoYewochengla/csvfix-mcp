# csvfix-mcp

[English](README.md) | 中文

把「脏表格」修好再交给 AI 的 MCP 服务器 —— 专治 ERP 导出、政务网站下载、微信/Excel 转手过来的 CSV 与 Excel。

## 它解决什么

| 真实症状 | 处理 |
|---|---|
| GBK / GB18030 / Big5 打开是 `锟斤拷` | 自动识别编码并转码，输出 UTF-8-SIG（Excel 双击打开中文不乱码） |
| 合并单元格表头（值只在左上角） | 拆开合并，补齐表头 |
| 表头上方有标题行 / 说明行 / 空行 | 按评分定位真实表头 |
| 多页导出每页都重复表头 | 删除重复表头行 |
| 金额是文本：`￥1,200.50`、`1 050`、全角 `１２０` | 转成数字 |
| 编号 / 电话 / 身份证前导零被吃掉 | 按文本列保留，零不丢 |
| 16 位以上长 ID 被 Excel 变成 `1.23E+17` | 报告里点名，不静默放过 |
| 重复行、重复列名、空行空列、缺列错位 | 清理并报告 |

原则：**先诊断再动手**。`profile_table` 只看不改；`clean_table` 才写文件，并且每次都留一份 `*.report.json` 审计。

## 不想自己动手？

工具免费。文件懒得处理，就交给我：

- 在仓库开一个 Issue，标题 `[清洗] 文件名 + 大小`（只要有 GitHub 账号，不用装任何东西）。
- 我回报价，24 小时内回传干净文件 + `report.json`（删了几行、改了什么、哪列有风险）。
- ¥9 单个文件（≤50MB）· ¥19 单文件 + 1 次返工 · ¥39 五个文件
- **USDC 支付**（Base / Polygon / Arbitrum）：`0xE7f68f3548b7f63247A62b49Ae1e3c3BAc0b6d77` —— 无需发票、无需注册、无需实名。

## 安装

需要 Python 3.9+ 和 [uv](https://docs.astral.sh/uv/)：

```bash
uvx --from git+https://github.com/DaoYewochengla/csvfix-mcp csvfix-mcp
```

首次运行会下载 pandas + numpy（约 22 MB）。国内网络直连 PyPI 实测卡住 >14 分钟，换清华镜像 **3.3 秒**装完：

```bash
export UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
uvx --from git+https://github.com/DaoYewochengla/csvfix-mcp csvfix-mcp
```

## 接入 MCP 客户端

Claude Desktop / Claude Code / Cline 等任意 stdio 客户端（`claude_desktop_config.json` 或 `mcp.json`）：

```json
{
  "mcpServers": {
    "csvfix": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/DaoYewochengla/csvfix-mcp", "csvfix-mcp"]
    }
  }
}
```

## 三个工具

### `profile_table` — 只读诊断

```json
{"path": "D:/导出/订单_2026-01.csv"}
```

返回：真实编码（如 `gb18030`）、分隔符、真实表头所在行、行/列数、逐列告警（乱码、数字存成文本、前导零、长 ID、混合类型、重复行）。

### `clean_table` — 清洗并输出

```json
{"path": "D:/导出/订单_2026-01.csv", "output": "D:/导出/订单_clean.csv", "dedupe": true, "format": "csv"}
```

返回清洗前后行数、识别到的原编码、删掉的重复行数、输出路径和 report 路径。

### `merge_tables` — 跨文件合并

```json
{"paths": ["D:/导出/一月.csv", "D:/导出/二月.xlsx"], "output": "D:/导出/q1.xlsx", "key": "编号"}
```

按列名对齐（顺序、命名、编码可以不同），可选按 `key` 去重。

## 边界（有意为之）

- **只处理本地文件**：数据不出本机，不上传任何服务器。
- **表头最多往下找 25 行**：再长的前导内容通常是文件本身有问题，而不是排版。
- **不编造数据**：空值就报空值，不猜不填。
- **不是 schema 校验器**：它负责把形状洗干净，语义规则请自己套。

## 批量 / 定制

几千个文件的批量清洗、每月固定流水线、或者这个工具还不支持的格式 —— 在本仓库开 issue 说明「输入长什么样 + 你要的干净是什么样」，会给报价。

## License

MIT
