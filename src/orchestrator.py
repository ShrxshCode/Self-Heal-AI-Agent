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
# 1. THE OBJECT STRUCTURE FOR GEMINI
# ==========================================
class CodeExecutionSchema(BaseModel):
    """Enforces that Gemini returns structured JSON matching this exact layout."""
    reasoning: str = Field(description="Step-by-step engineering logic or debugging analysis.")
    code: str = Field(description="The clean, complete, standalone Python script string.")


# ==========================================
# 2. THE GRAPH NODES (OUR WORK STATIONS)
# ==========================================
def generate_code_node(state: AgentState) -> dict:
    """Invokes Gemini to either write a fresh solution or repair a crashed script."""
    # Initialize the Gemini model using your configuration settings
    llm = ChatGoogleGenerativeAI(
        model="gemini-1.5-pro",
        google_api_key=Settings.GEMINI_API_KEY,
        temperature=0.1  # Low temperature makes code syntax more deterministic and precise
    )
    
    # Bind our Pydantic structural layout rule to the model output
    structured_llm = llm.with_structured_output(CodeExecutionSchema)
    
    # Pick the right system instruction prompt based on our current cycle attempt
    if state.get("retry_count", 0) == 0:
        system_instruction = CODE_GENERATOR_PROMPT
    else:
        system_instruction = CODE_HEALER_PROMPT

    # Package the target instructions with the running conversation logs
    full_messages = [HumanMessage(content=system_instruction)] + list(state["messages"])
    
    # Call Gemini
    response: CodeExecutionSchema = structured_llm.invoke(full_messages)
    
    # Record the AI response back into a format LangGraph's history list expects
    ai_msg = AIMessage(content=f"Reasoning: {response.reasoning}\n\nCode:\n{response.code}")
    
    return {
        "messages": [ai_msg],
        "generated_code": response.code
    }


def execute_code_node(state: AgentState) -> dict:
    """Takes the raw code string and drops it straight into the air-gapped Docker sandbox."""
    sandbox = DockerSandbox()
    
    # Run the code string in our secure container environment
    result = sandbox.execute_code(state["generated_code"])
    
    # Formulate a log message to feed back into the memory ledger
    if result["exit_code"] == 0:
        feedback_content = f"EXECUTION SUCCESSFUL!\nSTDOUT:\n{result['stdout']}"
        is_complete = True
    elif result["timed_out"]:
        feedback_content = f"EXECUTION FAILED: Script timed out (Infinite Loop detected)."
        is_complete = False
    else:
        feedback_content = f"EXECUTION CRASHED (Exit Code {result['exit_code']}).\nSTDERR TRACEBACK:\n{result['stderr']}"
        is_complete = False

    # Return updates to our state. LangGraph automatically appends messages and updates counts
    return {
        "messages": [HumanMessage(content=feedback_content)],
        "is_complete": is_complete,
        "retry_count": state.get("retry_count", 0) + (0 if is_complete else 1)
    }


# ==========================================
# 3. THE CONDITIONAL ROUTING RULES
# ==========================================
def route_after_execution(state: AgentState) -> Literal["generate_code", "__end__"]:
    """Determines if the application should loop back or terminate."""
    # If the script ran completely clean, wrap things up and exit!
    if state.get("is_complete", False):
        return END
    
    # Circuit Breaker: Stop endless cycles if we hit a hard 3-retry budget limit
    if state.get("retry_count", 0) >= 3:
        print("\n🛑 Circuit Breaker Triggered: Maximum retry attempts reached.")
        return END
        
    # Script failed but we have retries left -> Conveyor belt routes back to Gemini to fix it!
    print(f"\n🔄 Crash detected! Routing back to generation node (Attempt {state.get('retry_count', 0)}/3)...")
    return "generate_code"


# ==========================================
# 4. ASSEMBLING THE COMPLED GRAPH
# ==========================================
def create_orchestrator():
    # Initialize the graph with our custom memory ledger layout
    workflow = StateGraph(AgentState)
    
    # Register our nodes
    workflow.add_node("generate_code", generate_code_node)
    workflow.add_node("execute_code", execute_code_node)
    
    # Set the entrance door and direct lines
    workflow.set_entry_point("generate_code")
    workflow.add_edge("generate_code", "execute_code")
    
    # Attach our dynamic traffic laws after execution runs
    workflow.add_conditional_edges(
        "execute_code",
        route_after_execution
    )
    
    return workflow.compile()

# Compile a master reusable agent engine instance for main.py to pull
agent_engine = create_orchestrator()