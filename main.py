import os
import sys

# We need the project root on sys.path so that "src.orchestrator" resolves
# correctly regardless of the working directory the script is launched from.
# Without this, running the script from a different directory (e.g. via a
# test runner or CI job) would cause a ModuleNotFoundError.
project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

# --- DIAGNOSTIC PRINT ---
# Quick sanity check during development to confirm we're running from the
# expected directory and that the folder structure looks right before we
# try to import anything or open files by relative path.
print(f"DEBUG: Python is running from: {project_root}")
print(f"DEBUG: Available files/folders here: {os.listdir(project_root)}")
print("-" * 50)
# ------------------------

import json
from src.orchestrator import agent_engine


def run_evaluation():
    """
    Entry point for running a single benchmark problem through the
    self-healing agent pipeline. This function is intentionally kept
    procedural (load -> initialize -> run -> report) rather than split
    into many small functions, since it's a one-shot evaluation script
    rather than a reusable library component.
    """
    print("Initializing Self-Healing Agent Benchmarking Engine...\n")

    # 1. Load our test problem set from disk.
    # We store problems as JSON rather than hardcoding them so new test
    # cases can be added without touching this script.
    problem_path = os.path.join("tests", "problem_set.json")
    if not os.path.exists(problem_path):
        print(f"Error: Could not find {problem_path}")
        return

    with open(problem_path, "r", encoding="utf-8") as f:
        problems = json.load(f)

    # 2. For now we only evaluate the first problem in the set. Once this
    # single-problem flow is validated, this can be extended into a loop
    # that iterates over all problems and aggregates results.
    target_problem = problems[0]
    print(f"Current Challenge: {target_problem['title']}")
    print(f"Instruction: {target_problem['prompt']}\n")
    print("-" * 60)

    # 3. Build the initial state for the LangGraph agent.
    # LangGraph agents are modeled as state machines, so every run starts
    # from an explicit, fully-defined state dict rather than relying on
    # default/implicit values. This makes the graph's behavior predictable
    # and easy to debug, since we always know exactly what state it began
    # execution with.
    initial_state = {
        "messages": [],
        "current_problem_id": target_problem["id"],
        "generated_code": "",
        "retry_count": 0,
        "is_complete": False,
    }

    print("Processing Agent Flow Nodes...")

    # Seed the conversation with a single user message describing the
    # problem. This acts as the "kickoff" prompt that the first node in
    # the graph will read to decide what code to generate.
    initial_state["messages"].append(
        {"role": "user", "content": f"Problem Statement:\n{target_problem['prompt']}"}
    )

    # 4. Run the graph synchronously with .invoke(). This walks through
    # all nodes (generate -> validate -> repair, etc.) until the graph
    # reaches a terminal state, then returns the final state dict.
    final_output = agent_engine.invoke(initial_state)

    print("-" * 60)
    print("WORKFLOW COMPLETION REPORT")
    print("-" * 60)
    print(f"Final Success Status : {final_output.get('is_complete', False)}")
    print(f"Total Repair Cycles  : {final_output.get('retry_count', 0)}")

    # Only print the generated code if the agent actually succeeded, so we
    # don't confuse a failed/partial attempt for a validated solution.
    if final_output.get("is_complete", False):
        print("\nVerified Working Script Code:")
        print(final_output.get("generated_code"))
    else:
        print("\nPipeline failed to self-heal within the retry budget limit.")


if __name__ == "__main__":
    run_evaluation()