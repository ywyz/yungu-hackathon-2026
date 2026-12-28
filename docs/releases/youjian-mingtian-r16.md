# 《幼见明天》独立版 R16 发布记录

2026-12-28 · 第十至十六轮修复归档。独立版功能冻结，后续接入工作由 `kindergarten-manager-next` 承接。

## 版本与下载

| 项目 | 记录 |
| --- | --- |
| 起始提交 | [069e374](https://github.com/ywyz/yungu-hackathon-2026/commit/069e37412215f3b0a017179250fe9d6313c83052) |
| 冻结标签 | [youjian-mingtian-r16](https://github.com/ywyz/yungu-hackathon-2026/tree/youjian-mingtian-r16) |
| 版本页面 | [GitHub Release](https://github.com/ywyz/yungu-hackathon-2026/releases/tag/youjian-mingtian-r16) |
| 原始交付包 | [youjian-mingtian-r16-20261228.zip](https://github.com/ywyz/yungu-hackathon-2026/releases/download/youjian-mingtian-r16/youjian-mingtian-r16-20261228.zip) · 1,316,999 字节 |
| 校验文件 | [youjian-mingtian-r16-20261228.zip.sha256](https://github.com/ywyz/yungu-hackathon-2026/releases/download/youjian-mingtian-r16/youjian-mingtian-r16-20261228.zip.sha256) |

冻结包 SHA-256

```text
0ed82221d3c80775b97e5e72177e9925998d888d8d534dea2cfa133681a7dd73
```

原包内的 [R16 验收报告](../reaudit-round16/README.md) 记录本地冻结时的状态。本次发布保留原包字节，仓库另收录历史复审脚本和本发布记录。复核冻结包时请使用上表的原始交付包。GitHub 自动生成的源码下载包含整个仓库，文件范围和校验值均不同。

## 本轮验收

- 同一考勤使用八种不同的录入顺序和方式，休园时均退 30 元，恢复工作日后只退 9 月 3 日和 8 日，共 20 元。更正出勤后仍保留各段请假分界。
- 同日返园后再次病缺能独立跟进，旧电访和返园记录可查。首页与 11 号表的待联系名单一致。
- 后端 288 项通过，其中新增 18 项。保留 82 条依赖弃用警告。第十三至十五轮 Chrome 回归 18 项、独立业务复核 27 组均通过。并行运行时出现过页面操作失败，使用原脚本串行复验通过。
- 前端类型检查和构建通过，构建产物共 16 个文件。原包内 185 个应用文件及 16 个验收与业务文档文件均有 SHA-256 清单，可从标签逐项核对。

[修复前](../reaudit-round16/before.json) · [修复后](../reaudit-round16/after.json) · [核查记录](../reaudit-round16/observations.json) · [应用文件校验清单](../reaudit-round16/app-sha256.json)

## 使用边界

解压后可按 [应用说明](../../youjian-mingtian/README.md) 准备依赖。原包包含虚构演示样例和前端构建产物。已在隔离新库验证解压启动和页面资源，未在全新电脑验证安装或使用实体打印机。本次仅发布源码与归档，未部署应用或接入目标系统。
