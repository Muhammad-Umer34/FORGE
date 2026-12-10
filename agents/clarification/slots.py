"""
The slots the chat tools fill (purpose, visitor_actions, style) and the answer check the API still runs on an old
saved question. Only purpose gates the summary (D-459); the fixed questions were removed (D-458).
"""
from agents.clarification.schemas import NO_VISITOR_ACTION, VISITOR_ACTION_FEATURES, UserAnswer
from agents.state import ClarificationState, Question, Slot


VISITOR_ACTION_LABELS = {
    "contact-form": "A contact form",
    "order-request": "Send an order request",
    "booking": "Book a time",
    "whatsapp-chat": "Message on WhatsApp",
    NO_VISITOR_ACTION: "Just show information",
}


def init_slots() -> list[Slot]:
    return [
        Slot(name="purpose", importance="blocking"),
        Slot(name="visitor_actions", importance="optional"),   # D-459: a choice, never a gate
        Slot(name="style", importance="optional"),
    ]


def get_slot(c: ClarificationState, name: str) -> Slot:
    return next(s for s in c.slots if s.name == name)


def fill_slots_from_items(c: ClarificationState) -> None:
    """Fill slots that the request itself already answers. Never overwrites an answered slot."""
    actions = get_slot(c, "visitor_actions")
    if actions.status != "answered":
        found = [m.feature_id for m in c.matches if m.feature_id in VISITOR_ACTION_FEATURES]
        if found:
            actions.status, actions.values, actions.source = "answered", found, "user_stated"


def validate_answer(q: Question, answer: UserAnswer) -> str | None:
    """Return an error message when the answer does not fit the question (the API turns it into HTTP 422)."""
    if answer.question_id != q.question_id:
        return f"answer is for {answer.question_id}, but the open question is {q.question_id}"
    allowed = {o.option_id for o in q.options}
    if answer.kind == "option":
        if not answer.option_ids or any(o not in allowed for o in answer.option_ids):
            return "option_ids must be chosen from the question's options"
        if not q.multi_select and len(answer.option_ids) != 1:
            return "this question takes exactly one option"
        if NO_VISITOR_ACTION in answer.option_ids and len(answer.option_ids) > 1:
            return '"Just show information" cannot be chosen with other options'
        if q.max_selections and len(answer.option_ids) > q.max_selections:
            return f"choose at most {q.max_selections} options"
    elif answer.kind == "you_decide" and not q.allow_you_decide:
        return "'You decide' is not allowed for this question"
    elif answer.kind == "other" and (not q.allow_other_text or not (answer.text or "").strip()):
        return "a typed answer is not allowed for this question, or the text is empty"
    return None

