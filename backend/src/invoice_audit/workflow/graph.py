"""The workflow as a LangGraph graph.

State holds only ids. Everything else is in ordinary tables, so the API, the MCP server and reports
never read LangGraph's own format.
"""

import time
import uuid
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, RetryPolicy, interrupt
from opentelemetry.trace import Status, StatusCode

from invoice_audit.documents.reader import DocumentTimeout
from invoice_audit.extraction.provider import ProviderUnavailable
from invoice_audit.telemetry import STEP_SECONDS, tracer
from invoice_audit.workflow.steps import AlreadyPaid, NotPayable, Steps


class State(TypedDict, total=False):
    invoice_id: str
    revision: int
    decision_id: str
    problem: str | None


class Resume(TypedDict):
    """What the API hands over when a person has decided."""

    decision_id: str
    action: Literal["approve", "reject", "correct"]


Graph = CompiledStateGraph[State, None, State, State]
_WORTH_RETRYING = RetryPolicy(
    initial_interval=1.0,
    max_interval=10.0,
    max_attempts=3,
    retry_on=(ProviderUnavailable, DocumentTimeout),
)
_ALREADY_PAID = "This invoice number from this supplier has already been sent for payment."


def build_graph(steps: Steps, checkpointer: BaseCheckpointSaver[str]) -> Graph:
    def extract(state: State) -> State:
        steps.extract(_invoice_id(state), state["revision"])
        return {}

    def validate(state: State) -> State:
        steps.validate(_invoice_id(state), state["revision"])
        return {}

    def match(state: State) -> State:
        steps.match(_invoice_id(state), state["revision"])
        return {}

    def audit(state: State) -> State:
        steps.audit(_invoice_id(state), state["revision"])
        return {}

    def explain(state: State) -> State:
        steps.explain(_invoice_id(state), state["revision"])
        return {}

    def open_review(state: State) -> State:
        steps.open_review(_invoice_id(state), state.get("problem"))
        return {"problem": None}

    def human_review(state: State) -> Command[Literal["correct", "finalise"]]:
        """Stops here until a person decides. It has no side effect, so repeating it is harmless."""
        answer: Resume = interrupt({"revision": state["revision"]})
        return Command(
            update={"decision_id": answer["decision_id"]},
            goto="correct" if answer["action"] == "correct" else "finalise",
        )

    def correct(state: State) -> State:
        decision = uuid.UUID(state["decision_id"])
        return {"revision": steps.correct(_invoice_id(state), state["revision"], decision)}

    def finalise(state: State) -> Command[Literal["open_review", "__end__"]]:
        decision = uuid.UUID(state["decision_id"])
        try:
            steps.finalise(_invoice_id(state), state["revision"], decision)
        except AlreadyPaid:
            return Command(update={"problem": _ALREADY_PAID}, goto="open_review")
        except NotPayable as error:
            return Command(update={"problem": str(error)}, goto="open_review")
        return Command(goto="__end__")

    graph = StateGraph(State)
    nodes: list[Callable[[State], Any]] = [
        extract, validate, match, audit, explain, open_review, human_review, correct, finalise,
    ]  # fmt: skip
    for node in nodes:
        action: Any = _observed(node)  # the typed overloads do not accept a wrapped node
        graph.add_node(node.__name__, action, retry_policy=_WORTH_RETRYING)
    graph.add_edge(START, "extract")
    for before, after in (
        ("extract", "validate"),
        ("validate", "match"),
        ("match", "audit"),
        ("audit", "explain"),
        ("explain", "open_review"),
        ("open_review", "human_review"),
        ("correct", "validate"),
    ):
        graph.add_edge(before, after)
    return graph.compile(checkpointer=checkpointer)


def _invoice_id(state: State) -> uuid.UUID:
    return uuid.UUID(state["invoice_id"])


def _observed(node: Callable[[State], Any]) -> Callable[[State], Any]:
    """Add a span and a timing to a node. Waiting for a person is not timed."""
    name = node.__name__

    def wrapped(state: State) -> Any:
        if name == "human_review":
            return node(state)
        started = time.monotonic()
        with tracer.start_as_current_span(
            f"workflow.{name}",
            attributes={"invoice.id": state["invoice_id"], "invoice.revision": state["revision"]},
            record_exception=False,
            set_status_on_exception=False,
        ) as span:
            try:
                return node(state)
            except Exception as error:
                # Only the type: the message could quote the document.
                span.set_status(Status(StatusCode.ERROR, type(error).__name__))
                raise
            finally:
                STEP_SECONDS.labels(name).observe(time.monotonic() - started)

    wrapped.__name__ = name
    # LangGraph reads the return annotation to learn where a Command may go.
    wrapped.__annotations__ = node.__annotations__
    return wrapped
