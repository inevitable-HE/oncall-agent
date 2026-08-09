"""API 依赖装配：按 Settings 构建服务容器（挂载于 app.state，测试可注入隔离 Settings）。"""

from __future__ import annotations

from oncall_agent.application.chat_service import ChatService
from oncall_agent.application.ingestion_service import IngestionService
from oncall_agent.application.ops_service import OpsTaskService
from oncall_agent.application.retrieval_service import RetrievalService
from oncall_agent.config import Settings
from oncall_agent.infrastructure.db.database import make_session_factory
from oncall_agent.infrastructure.db.repository import DocumentRepository
from oncall_agent.infrastructure.models.factory import ModelFactory
from oncall_agent.infrastructure.vectorstore.milvus_repo import MilvusRepository
from oncall_agent.rag.generation import AnswerGenerator


class AppContainer:
    """进程内容器：settings → 全部服务。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.session_factory = make_session_factory(settings.database_url)
        self.repo = DocumentRepository()
        self.factory = ModelFactory(settings)
        self.milvus = MilvusRepository(settings)
        self.generator = AnswerGenerator(settings, self.factory)
        self.ingestion = IngestionService(
            settings, self.session_factory, self.repo, self.milvus, self.factory
        )
        self.retrieval = RetrievalService(
            settings,
            self.session_factory,
            self.repo,
            self.milvus,
            self.factory,
            self.generator,
        )
        self.chat = ChatService(
            settings, self.session_factory, self.factory, retrieval=self.retrieval
        )
        self.ops = OpsTaskService(
            settings, self.session_factory, self.factory, retrieval=self.retrieval
        )
