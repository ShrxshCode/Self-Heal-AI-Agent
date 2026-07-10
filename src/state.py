from typing import Annotated, Sequence, TypedDict
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class AgentState(TypedDict):
    """
    The master memory ledger for our self-healing loop.
    Every node in our LangGraph reads from this dictionary and writes back to it.
    """
    # 'messages' holds the entire back and forth chat history
    # Why do we need to keep track of all messages?
    # Because we want to be able to analyze the entire conversation history to understand the context of the current problem
    messages: Annotated[Sequence[BaseMessage], add_messages]

    # 'current_problem_id' is the ID of the problem we're currently working on
    current_problem_id: str

    # 'generated_code' is the code that has been generated so far
    generated_code: str

    # 'retry_count' is the number of times we've retried the current problem & the maximum number of retries allowed
    retry_count: int