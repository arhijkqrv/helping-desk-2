"""Triage pipeline: one function that turns the text of a request into
category, priority, responsible unit and workflow.

    text -> language
         -> category + confidence      (trained model)
         -> priority                   (trained model, raised by the urgency rules)
         -> department                 (routing table, or support desk if unsure)
         -> workflow + deadline        (app/workflow.py)
"""

from dataclasses import asdict, dataclass

from app import config, routing, workflow
from app.ai import classifier, priority_rules


@dataclass
class Triage:
    language: str
    category: str
    confidence: float
    probabilities: dict[str, float]
    priority: str
    model_priority: str
    signals: list[str]
    keywords: list[str]
    needs_review: bool
    department: str
    workflow: str
    sla_hours: int
    source: str = "model"      # "model" or "llm"

    def as_dict(self) -> dict:
        return asdict(self)


def triage(text: str) -> Triage:
    prediction = classifier.predict(text)
    rules = priority_rules.detect(text)
    priority = priority_rules.combine(prediction.priority, rules.level)
    needs_review = prediction.confidence < classifier.threshold()
    return Triage(
        language=prediction.language,
        category=prediction.category,
        confidence=prediction.confidence,
        probabilities=prediction.probabilities,
        priority=priority,
        model_priority=prediction.priority,
        signals=rules.signals,
        keywords=prediction.keywords,
        needs_review=needs_review,
        department=routing.route(prediction.category, needs_review),
        workflow=workflow.choose_workflow(priority, needs_review),
        sla_hours=config.SLA_HOURS[priority],
    )


def with_second_opinion(first: Triage, text: str, answer: dict | None) -> Triage:
    """Use the LLM's answer when the local model was not confident.

    The LLM may choose the category. For priority we keep the highest of the
    LLM's answer, the local model and the rules, so a request can not be
    talked down by its own text.
    """
    if not first.needs_review or not answer or not answer.get("category"):
        return first
    rules = priority_rules.detect(text)
    priority = priority_rules.combine(answer.get("priority") or first.model_priority, rules.level)
    return Triage(
        language=first.language,
        category=answer["category"],
        confidence=first.confidence,
        probabilities=first.probabilities,
        priority=priority,
        model_priority=first.model_priority,
        signals=first.signals,
        keywords=first.keywords,
        needs_review=False,
        department=routing.route(answer["category"], False),
        workflow=workflow.choose_workflow(priority, False),
        sla_hours=config.SLA_HOURS[priority],
        source="llm",
    )
