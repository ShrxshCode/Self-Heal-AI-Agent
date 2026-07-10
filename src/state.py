from typing import Annotated, Sequence, TypedDict
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """
    The master memory ledger for our self-healing loop.
    Every node in our LangGraph reads from this dictionary and writes back to it.
    """

    # We use TypedDict rather than a Pydantic model because LangGraph's
    # StateGraph is built around plain dict-based state internally. Nodes
    # return partial dicts that get merged into this shape on every step,
    # so keeping it a TypedDict avoids extra validation overhead on each
    # transition while still giving us type hints during development.

    # 'messages' holds the full back-and-forth conversation history between
    # the user, the LLM, and the sandbox feedback. We keep the entire
    # history (not just the latest message) because the healer prompt needs
    # to see prior failed attempts and their error output to reason about
    # what to fix, rather than repairing blind on each retry.
    #
    # The Annotated[..., add_messages] part is what makes this field special:
    # by default, LangGraph overwrites a state field entirely whenever a node
    # returns a new value for it. add_messages is a reducer function that
    # changes this behavior specifically for this field, so returning a new
    # message from a node appends it to the existing list instead of
    # replacing the whole history. This is the standard LangGraph pattern for
    # accumulating conversational state across nodes.
    messages: Annotated[Sequence[BaseMessage], add_messages]

    # Identifies which problem from the benchmark set this run is solving.
    # Kept in state (rather than passed around as a separate argument) so
    # any node can reference it without needing extra parameters threaded
    # through the graph.
    current_problem_id: str

    # The most recent code produced by generate_code_node. This gets
    # overwritten (not appended to) on each generation, since we only ever
    # care about the latest attempt, not a history of every version — the
    # reasoning behind each version already lives in `messages`.
    generated_code: str

    # Tracks how many repair attempts have been made so far. This does
    # double duty: generate_code_node uses it to decide whether to use the
    # fresh-generation prompt or the healer prompt, and route_after_execution
    # uses it as a circuit breaker to stop the loop once the retry budget
    # (currently capped at 3 in the orchestrator) is exhausted.
    retry_count: int