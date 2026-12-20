"""Voice tuning: how the SAME harness agent behaves on a live call.

The voice channel runs the exact agent, flow, tools and run controls the chat uses (thinking, flow, accuracy, knowledge
relevance, internet). These settings only change delivery: speech-friendly, conversational, interactive. They are sent as
`controls.voice` and validated here; anything unknown falls back to the default.

Client-only settings (silence before end of turn, barge-in, speaking rate, voice) are echoed back for the UI but do not
reach the model.
"""
from __future__ import annotations

from typing import Any, Dict, Literal, Mapping, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class VoiceTuning(BaseModel):
    model_config = ConfigDict(extra="ignore")

    style: Literal["conversational", "concise", "detailed"] = "conversational"
    length: Literal["short", "medium", "long"] = "short"
    persona: Literal["friendly", "professional", "empathetic"] = "friendly"
    language: str = Field(default="en-IN", max_length=12)
    interactive: bool = True            # ask one short follow-up question and check understanding
    # client-side (UI) settings, validated so the UI can trust the echo
    silence_ms: int = Field(default=900, ge=300, le=4000)
    barge_in: bool = True
    rate: float = Field(default=1.0, ge=0.6, le=1.6)
    voice_uri: str = Field(default="", max_length=200)


def parse_voice(raw: Optional[Mapping[str, Any]]) -> VoiceTuning:
    data = dict(raw or {})
    try:
        return VoiceTuning(**data)
    except ValidationError:
        clean: Dict[str, Any] = {}
        for key, val in data.items():                 # keep each valid field, drop the bad ones
            try:
                VoiceTuning(**{key: val})
                clean[key] = val
            except ValidationError:
                continue
        return VoiceTuning(**clean)


_LENGTH = {"short": "Answer in 1 to 3 short sentences (about 45 words).",
           "medium": "Answer in about 4 to 6 sentences (about 90 words).",
           "long": "You may use up to about 8 sentences, still one idea per sentence."}
_STYLE = {"conversational": "Talk like a helpful colleague on a phone call: natural, warm, plain words, contractions are fine.",
          "concise": "Be crisp and to the point; lead with the answer.",
          "detailed": "Explain step by step, but keep each sentence short enough to say in one breath."}
_PERSONA = {"friendly": "Tone: friendly and upbeat.", "professional": "Tone: calm and professional.",
            "empathetic": "Tone: patient and empathetic; acknowledge the caller's situation briefly before answering."}


def voice_directive(t: VoiceTuning) -> str:
    lines = [
        "VOICE CALL MODE. Your reply is spoken aloud by text-to-speech in a live call, not read.",
        _STYLE[t.style], _PERSONA[t.persona], _LENGTH[t.length],
        # Speed: the first sentence is spoken while the rest still streams, so it must be short and carry the answer.
        "Lead with the direct answer in your first sentence, in under 15 words, then add detail. No preamble such as "
        "'Great question' or 'Sure, let me explain'.",
        # Accuracy: a wrong number said aloud is worse than a short 'let me check'.
        "Accuracy first: only state figures, names, dates and statuses that come from a tool result, the knowledge "
        "base or this conversation in this turn. Never estimate or invent a number. For questions about the caller's "
        "data, use the data tools before answering. If the data isn't available, say so plainly and offer the next step.",
        "Speech recognition can mishear words: if a name, amount or ID in the question looks garbled or doesn't match "
        "the data, confirm it with the caller in one short question before acting on it.",
        "Never use markdown, bullet points, tables, code, emojis or URLs. Say numbers the way a person would "
        "(for example 'about 2.4 lakh rupees', 'twelve percent').",
        "If a tool returns a chart, table or long list, give the one or two key facts and say the details are on the screen.",
        f"Reply in the caller's language (default {t.language}); mixing Hindi and English is fine if the caller does.",
        "If the request is ambiguous, ask one short clarifying question instead of guessing.",
    ]
    if t.interactive:
        lines.append("End with one short, natural follow-up question when it helps the caller move forward; skip it when "
                     "they are clearly done.")
    return "\n".join(lines)


def public_voice(t: VoiceTuning) -> Dict[str, Any]:
    return t.model_dump()
