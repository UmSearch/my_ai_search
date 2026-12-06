import re
from dataclasses import dataclass
from abc import ABC, abstractmethod
from src.schemas.llm import LLMAnswerSchema
@dataclass(frozen=True)
class AnswerRequest:
    question: str
    search_query: str
    context: str


class LLMProvider(ABC):

    @abstractmethod
    def generate(self, question: str, search_query: str, context: str) -> LLMAnswerSchema:
        pass

    def generate_batch(self, requests: list[AnswerRequest]) -> list[LLMAnswerSchema]:
        return [self.generate(item.question, item.search_query, item.context)
                for item in requests]

    @abstractmethod
    def rewrite_query(
        self,
        question: str,
        intent: str | None = None,
    ) -> str:
        pass

    def classify_queries(self, questions: list[str]) -> list[str | None]:
        return [None for _ in questions]


def is_arithmetic_question(question: str) -> bool:
    number = r"(?:\d+(?:[.,]\d+)?|(?:ноль|один|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять))"
    operator = r"(?:умножить на|разделить на|плюс|минус|на|[+*/×÷-])"
    return re.fullmatch(
        rf"(?:(?:сколько (?:будет|получится)|посчитай|вычисли)\s+)?{number}\s*{operator}\s*{number}[?!.]*",
        question.strip().lower(),
    ) is not None
