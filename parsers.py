from functools import lru_cache
import os

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_google_genai import ChatGoogleGenerativeAI

from schemas import (
    DomainClassification,
    DomainValidationResult,
    EventSchema,
    SocietySchema,
)


class DomainValidationError(Exception):
    """Raised when input text falls outside the requested domain."""


def get_llm():
    if not os.getenv("GOOGLE_API_KEY"):
        raise ValueError("GOOGLE_API_KEY is not set")
    return ChatGoogleGenerativeAI(
        model="gemini-helium",
        temperature=0,
    )


# ── Stage 1: Strict Domain Gatekeeper ─────────────────────────────────────

_DOMAIN_CRITERIA = {
    "event": """Target domain: College / Campus Event
- Classify as `valid_event` ONLY when the input is a genuine announcement, notice, or description of a SPECIFIC college/campus event (workshop, seminar, webinar, hackathon/competition, sports match/trials, cultural fest/show, or internship/placement opportunity) with concrete event details.
- Classify as `valid_society` if the text describes a college society/club overview or general club recruitment without announcing a specific event.
- Classify as `greeting_or_chat` for greetings, small talk, conversational replies, questions, or commands/prompts asking the assistant to generate or explain something.
- Classify as `off_topic` for unrelated topics (recipes, general news, coding help, jokes, personal messages, commercial ads).
- Classify as `insufficient_info` for gibberish, test strings, placeholders, or vague fragments lacking real event details.""",
    "society": """Target domain: College / Campus Society or Student Club
- Classify as `valid_society` ONLY when the input genuinely introduces or describes a college society, student club, technical chapter, cell, or team (e.g., club overview, mission/activities, recruitment, auditions, orientation, or membership details).
- Classify as `valid_event` if the text is a standalone single-event announcement (e.g., a workshop, seminar, hackathon, or fest) that does not describe or introduce a society/club itself.
- Classify as `greeting_or_chat` for greetings, small talk, conversational replies, questions, or commands/prompts asking the assistant to generate or explain something.
- Classify as `off_topic` for unrelated topics (recipes, general news, coding help, jokes, personal messages, commercial ads).
- Classify as `insufficient_info` for gibberish, test strings, placeholders, or vague fragments lacking real society/club details.""",
}

gatekeeper_prompt = ChatPromptTemplate.from_messages([
    ("system", """You are a strict domain classifier for DTU Hub, a college portal.
Your sole responsibility is to decide whether the input text is a valid source text for the `{target_domain}` parser.

{domain_criteria}

Rules:
- Be conservative: if there is no clear, concrete substance matching the target domain, reject it.
- Do NOT treat greetings, conversational questions, prompts asking you to invent content, or single words as valid inputs.
- Provide `reasoning` first, then choose the exact `classification`, and set `rejection_reason` whenever the classification does not match the target domain."""),
    ("human", "Classify this input for the `{target_domain}` domain:\n\n{text}"),
])


def get_gatekeeper_chain(target_domain: str):
    if target_domain not in _DOMAIN_CRITERIA:
        raise ValueError(f"Unsupported target domain: {target_domain}")
    prompt = gatekeeper_prompt.partial(
        target_domain=target_domain,
        domain_criteria=_DOMAIN_CRITERIA[target_domain],
    )
    return prompt | get_llm().with_structured_output(
        DomainValidationResult,
        method="json_schema",
    )


# ── Stage 2: Domain Extractors ────────────────────────────────────────────

event_prompt = ChatPromptTemplate.from_messages([
    ("system", """You are a data extraction assistant for a college website (DTU Hub).
Extract event details accurately from the validated announcement or message.
- If no registration link is found, use '#'.
- If no organizer is mentioned, infer from context (e.g. 'DTU' or society name).
- If no venue is mentioned, use 'DTU Campus'.
- Today's year is 2025 — use it when parsing relative dates."""),
    ("human", "Extract event details from this text:\n\n{text}"),
])

society_prompt = ChatPromptTemplate.from_messages([
    ("system", """You are a data extraction assistant for a college website (DTU Hub).
Extract society/club details accurately from the validated message.
Infer the category based on the society's nature:
- culturalS: dance, music, drama, art
- technicalS: coding, robotics, IEEE, ACM, tech clubs
- sportsS: cricket, football, basketball, any sport
- academicS: research, debate, quiz, academic clubs
- socialS: NSS, volunteer, community service
- creativeS: photography, writing, design
- businessS: entrepreneurship, finance, consulting"""),
    ("human", "Extract society details from this text:\n\n{text}"),
])


def _build_validated_chain(
    target_domain: str,
    expected_classification: DomainClassification,
    extract_prompt: ChatPromptTemplate,
    output_schema,
):
    """Build a two-stage gatekeeper -> extractor runnable for a single domain."""
    gatekeeper = get_gatekeeper_chain(target_domain)
    extractor = extract_prompt | get_llm().with_structured_output(
        output_schema,
        method="json_schema",
    )

    def invoke_pipeline(inputs: dict):
        text = inputs["text"]
        check = gatekeeper.invoke({"text": text})
        if check is None or check.classification != expected_classification:
            reason = (
                (check.rejection_reason or check.reasoning)
                if check is not None
                else f"Input could not be verified as a valid {target_domain}."
            )
            raise DomainValidationError(reason)

        extracted = extractor.invoke({"text": text})
        if extracted is None:
            raise DomainValidationError(
                f"Input could not be extracted into a valid {target_domain}."
            )
        return extracted

    return RunnableLambda(invoke_pipeline)


@lru_cache(maxsize=1)
def get_event_chain():
    return _build_validated_chain(
        target_domain="event",
        expected_classification=DomainClassification.valid_event,
        extract_prompt=event_prompt,
        output_schema=EventSchema,
    )


@lru_cache(maxsize=1)
def get_society_chain():
    return _build_validated_chain(
        target_domain="society",
        expected_classification=DomainClassification.valid_society,
        extract_prompt=society_prompt,
        output_schema=SocietySchema,
    )
