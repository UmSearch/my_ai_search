from typing import Generic, TypeVar, Literal
from uuid import UUID
from urllib.parse import urlsplit
from datetime import datetime
import re
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from src.models.enums import UserRole

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class NegativeAnswer(BaseModel):
    id: UUID
    conversation_id: UUID
    rated_at: datetime
    question: str
    answer: str
    status: str | None


class FeedbackPage(Page[NegativeAnswer]):
    positive: int


class AdminInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class PatchInput(AdminInput):
    @model_validator(mode="after")
    def nonempty(self):
        if not self.model_fields_set or any(
            getattr(self, key) is None for key in self.model_fields_set
        ):
            raise ValueError("Передайте хотя бы одно поле; null не допускается")
        return self


class DocumentCreate(AdminInput):
    title: str = Field(min_length=1, max_length=512, pattern=r"\S")
    content: str = Field(min_length=1, max_length=300000, pattern=r"\S")
    source_url: str = Field(max_length=2048)

    @field_validator("source_url")
    @classmethod
    def validate_url(cls, value):
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Нужна HTTP(S)-ссылка без учётных данных")
        return value


class DocumentPatch(PatchInput):
    title: str | None = Field(default=None, min_length=1, max_length=512, pattern=r"\S")
    content: str | None = Field(default=None, min_length=1, max_length=300000, pattern=r"\S")


class DocumentImport(AdminInput):
    url: str

    @field_validator("url")
    @classmethod
    def knowledge_url(cls, value):
        parsed = urlsplit(value.strip())
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError("Нужна HTTPS-ссылка на статью базы знаний")
        if parsed.hostname == "help.dreamkas.ru" and parsed.path.startswith("/kb/"):
            return f"https://help.dreamkas.ru{parsed.path}"
        match = re.match(r"^/wiki/spaces/[^/]+/pages/([0-9]+)(?:/|$)", parsed.path)
        if parsed.hostname == "crystals.atlassian.net" and match:
            return f"https://crystals.atlassian.net/wiki/spaces/SR10SUPPORT/pages/{match[1]}"
        raise ValueError("Поддерживаются статьи help.dreamkas.ru/kb/ и crystals.atlassian.net")


class UserPatch(PatchInput):
    role: UserRole | None = None
    is_active: bool | None = None


class EscalationPatch(AdminInput):
    work_status: Literal["new", "in_progress", "resolved", "closed"] | None = None
    assigned_to: int | None = None
    resolution: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_patch(self):
        if not self.model_fields_set:
            raise ValueError("Нет изменений")
        if any(
            getattr(self, key) is None
            for key in self.model_fields_set - {"assigned_to"}
        ):
            raise ValueError("Поле не может быть пустым")
        return self


class UnansweredClusterSchema(BaseModel):
    cluster_key: str = Field(description="Нормализованный текст вопроса (в нижнем регистре) для группировки и закрытия кластера")
    question: str = Field(min_length=1, description="Вопрос на который пользователи не получили ответ")
    unique_users_count: int = Field(ge=1, description="Кол-во уникальных пользователей, что не получили ответ на вопрос")
    total_attempts: int = Field(ge=1, description="Сколько всего раз пользователи спросили")
    last_asked_at: datetime = Field(description="Последнее обращение")
    sample_conversation_id: UUID | None = Field(default=None, description="Поле для директора, чтобы была возможность открыть диалог")

class AnalyticsOverviewSchema(BaseModel):
    total_questions: int = Field(ge=0, description="Общее количество вопросов пользователей за выбранный период")
    answered_count: int = Field(ge=0, description="Количество вопросов, на которые система дала уверенный ответ")
    unanswered_count: int = Field(ge=0, description="Количество вопросов без ответа (переведённых на специалиста)")
    answer_rate: float = Field(ge=0.0, le=100.0, description="Доля успешных ответов системы в процентах (от 0 до 100)")
    open_clusters_count: int = Field(ge=0, description="Количество уникальных неотвеченных тем, ожидающих добавления в базу знаний") 

class UnansweredDismissRequest(AdminInput):
    cluster_key: str = Field(min_length=1, pattern=r"\S")


class UnansweredResolveRequest(AdminInput):
    cluster_key: str = Field(description="Ключ закрываемого кластера неотвеченных вопросов")
    title: str = Field(min_length=1, max_length=512, pattern=r"\S", description="Заголовок новой статьи в базе знаний")
    content: str = Field(min_length=1, max_length=300000, pattern=r"\S", description="Текст ответа, который будет проиндексирован для поиска")
    source_url: str = Field(max_length=2048, default="https://radik-search.ru", description="Ссылка на источник информации (по умолчанию внутренняя база знаний)")

    @field_validator("source_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Нужна HTTP(S)-ссылка без учётных данных")
        return value
