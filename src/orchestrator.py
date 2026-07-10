from typing import Literal
from pydantic import BaseModel, Field
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, StateGraph

from config.settings import Settings
from src.prompts import CODE_GENERATOR_PROMPT, CODE_HEALER_PROMPT
from src.sandbox import DockerSandbox
from src.state import AgentState

# ==========================================
# 1. STRUCTURED OUTPUT SCHEMA
# ==========================================
# We use a Pydantic schema here instead of parsing raw text because LLM
# output is otherwise unpredictable in format (extra prose, markdown fences,
# inconsistent field names, etc). Binding this schema to the model via
# with_structured_output() forces Gemini to return JSON that maps directly
# onto these two fields, so downstream code never has to guess at parsing.
class CodeExecutionSchema(BaseModel):
    """Enforces that Gemini returns structured JSON matching this exact layout."""
    reasoning: str = Field(description="Step-by-step engineering logic or debugging analysis.")
    code: str = Field(description="The clean, complete, standalone Python script string.")


# ==========================================
# 2. GRAPH NODES
# ==========================================
# Each node is a plain function that takes the current state and returns a
# partial state update. This is the core LangGraph pattern: nodes don't
# mutate state directly, they return dicts that get merged into it. That
# keeps each node testable in isolation and keeps state transitions explicit.

def generate_code_node(state: AgentState) -> dict:
    """Invokes Gemini to either write a fresh solution or repair a crashed script."""
    # Low temperature keeps code generation close to deterministic. We're
    # not looking for creative variation here, just consistent, syntactically
    # valid Python, so we bias the model toward its most likely tokens.
    llm = ChatGoogleGenerativeAI(
        model="gemini-1.5-pro",
        google_api_key=Settings.GEMINI_API_KEY,
        temperature=0.1
    )

    # Wrap the model so every response is validated against our schema
    # instead of returned as a free-form string.
    structured_llm = llm.with_structured_output(CodeExecutionSchema)

    # This is the branching point that makes the agent "self-healing":
    # on the first attempt we use a prompt that generates code from scratch,
    # but on every retry after that we switch to a healer prompt that's
    # written specifically to reason about a prior failure and patch it,
    # rather than starting over blind.
    if state.get("retry_count", 0) == 0:
        system_instruction = CODE_GENERATOR_PROMPT
    else:
        system_instruction = CODE_HEALER_PROMPT

    # Prepend the chosen instruction to the existing message history so the
    # model has full context of what's already been tried and why it failed.
    full_messages = [HumanMessage(content=system_instruction)] + list(state["messages"])

    response: CodeExecutionSchema = structured_llm.invoke(full_messages)

    # We log both the reasoning and the code back into the message history
    # (not just the code) so that future retries can see the model's own
    # explanation of its choices, which tends to produce better self-correction
    # on the next pass than code alone would.
    ai_msg = AIMessage(content=f"Reasoning: {response.reasoning}\n\nCode:\n{response.code}")

    return {
        "messages": [ai_msg],
        "generated_code": response.code
    }


def execute_code_node(state: AgentState) -> dict:
    """Takes the raw code string and drops it straight into the air-gapped Docker sandbox."""
    # Executing untrusted, LLM-generated code directly on the host would be
    # a serious security risk, so everything runs inside an isolated Docker
    # container that has no access to the rest of the system.
    sandbox = DockerSandbox()

    result = sandbox.execute_code(state["generated_code"])

    # We translate the raw sandbox result into a natural-language feedback
    # message rather than passing the raw dict along. This matters because
    # that feedback becomes part of the message history the LLM reads on
    # the next retry, so it needs to be something the model can actually
    # reason about (a traceback, a timeout notice, etc), not just a status code.
    if result["exit_code"] == 0:
        feedback_content = f"EXECUTION SUCCESSFUL!\nSTDOUT:\n{result['stdout']}"
        is_complete = True
    elif result["timed_out"]:
        feedback_content = "EXECUTION FAILED: Script timed out (Infinite Loop detected)."
        is_complete = False
    else:
        feedback_content = f"EXECUTION CRASHED (Exit Code {result['exit_code']}).\nSTDERR TRACEBACK:\n{result['stderr']}"
        is_complete = False

    # Only increment retry_count on failure, since a successful run doesn't
    # consume a repair attempt. LangGraph merges this dict into the existing
    # state rather than replacing it outright.
    return {
        "messages": [HumanMessage(content=feedback_content)],
        "is_complete": is_complete,
        "retry_count": state.get("retry_count", 0) + (0 if is_complete else 1)
    }


# ==========================================
# 3. CONDITIONAL ROUTING
# ==========================================
def route_after_execution(state: AgentState) -> Literal["generate_code", "__end__"]:
    """Determines if the application should loop back or terminate."""
    # Happy path: the code ran without errors, so there's nothing left to fix.
    if state.get("is_complete", False):
        return END

    # This is our circuit breaker. Without a hard cap, a persistently broken
    # prompt or an unsolvable problem could send the graph into an infinite
    # generate -> fail -> retry loop, burning API calls indefinitely. Capping
    # retries at 3 keeps the cost and runtime of a single evaluation bounded.
    if state.get("retry_count", 0) >= 3:
        print("\nCircuit breaker triggered: maximum retry attempts reached.")
        return END

    # Otherwise we still have budget left, so route back to the generator
    # node. Because retry_count is now > 0, the next call to
    # generate_code_node will automatically pick the healer prompt instead
    # of the fresh-generation prompt.
    print(f"\nCrash detected. Routing back to generation node (attempt {state.get('retry_count', 0)}/3)...")
    return "generate_code"


# ==========================================
# 4. GRAPH ASSEMBLY
# ==========================================
def create_orchestrator():
    # StateGraph is LangGraph's core abstraction: a graph of nodes that all
    # read from and write to a single shared state object (AgentState).
    # This gives us a clear, inspectable execution flow instead of a tangle
    # of nested function calls.
    workflow = StateGraph(AgentState)

    workflow.add_node("generate_code", generate_code_node)
    workflow.add_node("execute_code", execute_code_node)

    # Execution always starts at code generation.
    workflow.set_entry_point("generate_code")

    # Generation is always followed by execution; there's no branching here
    # because every generated script needs to be validated before we decide
    # what to do next.
    workflow.add_edge("generate_code", "execute_code")

    # After execution, the routing function decides dynamically whether to
    # loop back for a repair attempt or terminate the graph.
    workflow.add_conditional_edges(
        "execute_code",
        route_after_execution
    )

    return workflow.compile()


# Compiled once at import time so main.py (and the evaluation script) can
# reuse the same graph instance rather than rebuilding it on every call.
agent_engine = create_orchestrator()