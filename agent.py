"""The research agent itself.

This implements a ReAct-style loop (Reason + Act): the model alternates
between *thinking*, *acting* (calling a tool), and *observing* the result,
until it decides it can *answer*.

The loop uses a plain text protocol rather than vendor-specific function
calling, so the exact same agent works unchanged across Gemini, Groq, or any
other provider that implements `LLMProvider`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from llm import LLMProvider
from tools import SearchError, Source, web_search

# A function that performs a search: (query, max_results) -> list[Source].
# Injecting this (rather than hard-calling `web_search`) keeps the agent
# testable and lets you swap in a different tool without touching this file.
SearchFn = Callable[[str, int], "list[Source]"]

# Called after every completed step so callers can render progress live.
StepCallback = Callable[["AgentStep"], None]


# --------------------------------------------------------------------------
# Data structures
# --------------------------------------------------------------------------

@dataclass
class AgentStep:
    """One iteration of the agent's reasoning loop."""

    index: int
    thought: str = ""
    action: str | None = None          # e.g. "search", or None for an answer
    action_input: str | None = None    # the tool's argument
    observation: str | None = None     # what the tool returned


@dataclass
class AgentResult:
    """The final result of an agent run."""

    question: str
    answer: str
    steps: list[AgentStep] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)


# --------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are a careful research assistant. You answer questions accurately and \
cite your sources honestly.

You work in a loop. On each turn, reply in EXACTLY one of these two formats.

(1) To search the web:
THOUGHT: <why a search is needed>
ACTION: search
ACTION_INPUT: <a short, focused search query>

(2) To give your final answer:
THOUGHT: <why you are ready to answer>
ANSWER: <a clear, well-structured answer that cites sources inline as [1], [2]>

Rules:
- Search when the question needs current information or facts you are unsure of.
- If you can answer reliably from general knowledge, answer immediately.
- Base factual claims on the OBSERVATION text. Never invent sources or data.
- If the search results do not answer the question, say so plainly.
- Do not output both an ACTION and an ANSWER in the same turn.
"""

# Appended (not stored) to each prompt to nudge the model to continue.
_CONTINUE_HINT = "\nContinue. Reply with either an ACTION or an ANSWER.\n"


# --------------------------------------------------------------------------
# Response parsing
# --------------------------------------------------------------------------

@dataclass
class ParsedResponse:
    """The structured fields pulled out of a raw LLM response."""

    thought: str | None
    action: str | None
    action_input: str | None
    answer: str | None


def _extract(label: str, text: str) -> str | None:
    """Return the text following `LABEL:` up to the next label line or end.

    Case-insensitive and tolerant of extra whitespace. Because the regex
    matches `LABEL:` with its trailing colon, "ACTION" will not accidentally
    capture an "ACTION_INPUT:" line.
    """
    pattern = rf"{label}:[ \t]*(.*?)(?=\n[A-Z_]+:|\Z)"
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else None


def parse_response(text: str) -> ParsedResponse:
    """Parse a raw LLM response into ReAct components. Never raises."""
    return ParsedResponse(
        thought=_extract("THOUGHT", text),
        action=_extract("ACTION", text),
        action_input=_extract("ACTION_INPUT", text),
        answer=_extract("ANSWER", text),
    )


# --------------------------------------------------------------------------
# Agent
# --------------------------------------------------------------------------

class ResearchAgent:
    """A ReAct-style agent that researches questions using a web-search tool."""

    def __init__(
        self,
        llm: LLMProvider,
        max_iterations: int = 5,
        search_results: int = 5,
        search_fn: SearchFn = web_search,
    ):
        self.llm = llm
        self.max_iterations = max_iterations
        self.search_results = search_results
        self._search_fn = search_fn

    def run(
        self,
        question: str,
        on_step: StepCallback | None = None,
    ) -> AgentResult:
        """Research `question` and return an AgentResult.

        `on_step`, if given, is called once per completed step — useful for
        streaming progress to a CLI or web UI.
        """
        steps: list[AgentStep] = []
        sources: list[Source] = []
        scratchpad = f"QUESTION: {question}\n"

        for index in range(1, self.max_iterations + 1):
            raw = self.llm.complete(SYSTEM_PROMPT, scratchpad + _CONTINUE_HINT)
            parsed = parse_response(raw)

            # Case 1: the model gave a final answer -> done.
            if parsed.answer:
                step = AgentStep(index=index, thought=parsed.thought or "")
                steps.append(step)
                _emit(on_step, step)
                return AgentResult(question, parsed.answer, steps, sources)

            # Case 2: the model wants to search -> run the tool and loop.
            if (parsed.action or "").strip().lower() == "search" and parsed.action_input:
                observation, found = self._do_search(parsed.action_input)
                sources.extend(found)
                step = AgentStep(
                    index=index,
                    thought=parsed.thought or "",
                    action="search",
                    action_input=parsed.action_input,
                    observation=observation,
                )
                steps.append(step)
                _emit(on_step, step)
                scratchpad += _render_step(step)
                continue

            # Case 3: response did not fit the protocol. Rather than loop
            # forever, treat whatever the model said as the answer.
            fallback = (parsed.answer or raw or "").strip()
            step = AgentStep(
                index=index,
                thought=parsed.thought or "",
                observation="(model response did not match the expected format)",
            )
            steps.append(step)
            _emit(on_step, step)
            return AgentResult(question, fallback, steps, sources)

        # Iteration budget exhausted -> ask once more for a definitive answer.
        answer = self._force_answer(scratchpad)
        return AgentResult(question, answer, steps, sources)

    # -- internals ----------------------------------------------------------

    def _do_search(self, query: str) -> tuple[str, list[Source]]:
        """Run the search tool, returning (observation_text, sources)."""
        try:
            results = self._search_fn(query, self.search_results)
        except SearchError as exc:
            return f"Search error: {exc}", []
        if not results:
            return "No results found for that query.", []
        rendered = "\n".join(
            source.render(i) for i, source in enumerate(results, 1)
        )
        return rendered, results

    def _force_answer(self, scratchpad: str) -> str:
        """Make one final call that must produce an answer."""
        prompt = (
            scratchpad
            + "\nYou have used all available research steps. Provide your best "
            "ANSWER now, based only on what you have found above."
        )
        raw = self.llm.complete(SYSTEM_PROMPT, prompt)
        return parse_response(raw).answer or raw.strip()


def _render_step(step: AgentStep) -> str:
    """Render a completed step back into scratchpad text for the next turn."""
    parts = [f"\nTHOUGHT: {step.thought}"]
    if step.action:
        parts.append(f"ACTION: {step.action}")
        parts.append(f"ACTION_INPUT: {step.action_input}")
    if step.observation:
        parts.append(f"OBSERVATION:\n{step.observation}")
    return "\n".join(parts) + "\n"


def _emit(callback: StepCallback | None, step: AgentStep) -> None:
    """Invoke the optional step callback, if one was supplied."""
    if callback is not None:
        callback(step)