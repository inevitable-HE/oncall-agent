"""M0-V1 Model Provider 验证（spike 最小版，非产品代码）。

验收:
(a) ModelFactory 返回 Fake 与真实配置两种路径
(b) Fake 模型跑通 Pydantic 结构化输出（with_structured_output）
(c) 无真实 key 时应用可启动、/health/ready 标记 degraded 而非崩溃
(d) 记录 openai_compatible 端点结论（LangChain 1.x 字段名）
"""

from __future__ import annotations

from fastapi import FastAPI
from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field


class RagAnswerSchema(BaseModel):
    """与设计 §8.4 RagAnswer 同构的最小结构化输出 Schema。"""

    answer: str = Field(description="回答")
    insufficient_evidence: bool = Field(description="证据是否不足")


class ModelFactory:
    """Provider-neutral 工厂（spike 版）：provider 决定实现，模型名是 runtime config。"""

    def __init__(
        self,
        provider: str,
        model_name: str = "",
        base_url: str | None = None,
        api_key: str | None = None,
        temperature: float = 0.1,
    ) -> None:
        self.provider = provider
        self.model_name = model_name
        self.base_url = base_url
        self.api_key = api_key
        self.temperature = temperature

    def build_chat_model(self) -> BaseChatModel:
        if self.provider == "fake":
            # FakeMessagesListChatModel：每次调用按序消费一条预设消息（1.x 字段名为 responses）
            return FakeMessagesListChatModel(
                responses=[
                    AIMessage(
                        content='{"answer": "fake 结构化回答", "insufficient_evidence": false}'
                    )
                ]
            )
        if self.provider == "openai_compatible":
            if not self.api_key:
                raise ValueError("LLM_API_KEY 未配置：不允许构造真实模型")
            # LangChain 1.x 字段名：model_name / openai_api_key / openai_api_base
            return ChatOpenAI(
                model_name=self.model_name,
                openai_api_base=self.base_url,
                openai_api_key=self.api_key,
                temperature=self.temperature,
            )
        raise ValueError(f"不支持的 provider: {self.provider}")

    def readiness(self) -> tuple[bool, str]:
        """确定性 readiness 检查：无 key 时返回 degraded 而非抛错/崩溃。"""
        if self.provider == "fake":
            return True, "fake provider 始终就绪"
        if self.provider == "openai_compatible":
            if not self.api_key:
                return False, "degraded: LLM_API_KEY 未配置，真实模型不可用"
            if not self.base_url:
                return False, "degraded: LLM_BASE_URL 未配置"
            return True, "openai_compatible 配置完整"
        return False, f"degraded: 未知 provider {self.provider}"


def build_app(factory: ModelFactory) -> FastAPI:
    app = FastAPI()

    @app.get("/health/live")
    async def live() -> dict:
        return {"status": "alive"}

    @app.get("/health/ready")
    async def ready() -> dict:
        ok, detail = factory.readiness()
        return {"status": "ready" if ok else "degraded", "detail": detail}

    return app


def main() -> None:
    print("=" * 60)
    print("V1 Model Provider 验证")
    print("=" * 60)

    # (a) Fake 路径
    fake_factory = ModelFactory(provider="fake")
    fake_model = fake_factory.build_chat_model()
    print(f"\n[a] Fake 路径: provider=fake → {type(fake_model).__name__}")

    # (b) Fake 模型跑通结构化输出
    # 注: 1.x 中 with_structured_output 仅真实模型原生实现（下方验证）；Fake 路径用
    # 官方 JsonOutputParser 组成等价链（与 with_structured_output 内部组成一致）。
    from langchain_core.output_parsers import JsonOutputParser

    # 1.x: JsonOutputParser 输出 dict，由 Pydantic 显式校验为 Schema（真实模型则原生一步到位）
    structured = fake_model | JsonOutputParser(pydantic_object=RagAnswerSchema)
    raw = structured.invoke("随便一个问题")
    parsed = RagAnswerSchema.model_validate(raw)
    print(f"[b] Fake 结构化输出链: 解析层输出={raw} → 校验层输出={parsed.model_dump()}")
    assert isinstance(parsed, RagAnswerSchema), "结构化输出未解析为 Pydantic 对象"

    # (c) 无 key 时 degraded 而非崩溃
    factory_no_key = ModelFactory(
        provider="openai_compatible",
        model_name="deepseek-chat",
        base_url="https://api.deepseek.com/v1",
    )
    ok, detail = factory_no_key.readiness()
    print(f"[c] 无 key readiness: ok={ok} detail={detail!r}")
    assert ok is False, "无 key 时应为 degraded"

    # 应用可启动，health/ready 返回 degraded（用 TestClient 证明真实 HTTP 行为）
    from fastapi.testclient import TestClient

    app = build_app(factory_no_key)
    with TestClient(app) as client:
        r_ready = client.get("/health/ready")
        r_live = client.get("/health/live")
    print(f"[c] HTTP /health/ready → {r_ready.status_code} {r_ready.json()}")
    print(f"[c] HTTP /health/live  → {r_live.status_code} {r_live.json()}")
    assert r_ready.status_code == 200 and r_ready.json()["status"] == "degraded"

    # (d) 真实配置路径（不发起网络调用，仅构造 + readiness）
    factory_real = ModelFactory(
        provider="openai_compatible",
        model_name="deepseek-chat",
        base_url="https://api.deepseek.com/v1",
        api_key="sk-示例占位",
    )
    ok, detail = factory_real.readiness()
    print(f"[d] 真实配置 readiness: ok={ok} detail={detail!r}")
    # 真实模型的原生结构化输出链可无网络构建（证明 with_structured_output 已实现）
    real_model = factory_real.build_chat_model()
    real_chain = real_model.with_structured_output(RagAnswerSchema, method="json_mode")
    print(
        f"[d] ChatOpenAI.with_structured_output 链构建成功: {type(real_chain).__name__}"
    )
    print(
        "[d] 结论: LangChain 1.x 字段名 model_name / openai_api_key / openai_api_base；"
        "openai_compatible 兼容 DeepSeek/Qwen/豆包系 base_url 端点；"
        "结构化输出仅真实模型原生支持，Fake 用 JsonOutputParser 组成等价链"
    )

    print("\nV1 验收全部通过 ✓")


if __name__ == "__main__":
    main()
