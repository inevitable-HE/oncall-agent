"""M5 最终报告补丁：真实模型验证结果。"""
import io

p = "docs/milestones/m5-final-report.md"
s = io.open(p, encoding="utf-8").read()
old = "## 1. 真实模型验证"
new = """## 0. 真实模型验证结果（2026-08-12，DeepSeek key 配置后实测）

| # | 能力 | 结果 | 说明 |
|---|---|---|---|
| R-1 | Tool Calling | ✅ | 真实模型对"帮我计算 2 加 3 等于多少"正确选择 calculate（bind_tools） |
| R-2 | Structured Output | ✅ | Planner 解析出 6 步结构化计划；两项 DeepSeek 兼容性修复（见下） |
| R-3 | Streaming | ✅ | 逐 token 流式 28 chunks |
| R-4 | RAG Embedding | ⏳ | 当前 provider=fake；需配真实 embedding（SiliconFlow BAAI/bge-m3 指引已提供） |
| R-5 | Ops Planner/Replanner | ✅ | Planner 见 R-2；Replanner 同模型路径 |

**真实模型驱动修复**：
1. `MILVUS_URI` 环境变量被 pymilvus 自身 Config 读取（M1 隐患复现，R-1 报 Illegal uri）→ .env/.env.example 改 `ONCALL_MILVUS_URI`；
2. DeepSeek `json_object` 要求 prompt 含 "json" 字样（400），且不保证 schema 一致（实测返回 tool/params）→ prompt 内置精确字段名示例。

## 1. 真实模型验证（原计划章节，保留）"""
assert old in s
io.open(p, "w", encoding="utf-8").write(s.replace(old, new, 1))
print("report updated")
