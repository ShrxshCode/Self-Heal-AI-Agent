import os
import sys

project_root = os.path.dirname(os.path.abspath(__file__))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

# --- DIAGNOSTIC PRINT ---
print(f"DEBUG: Python is running from: {project_root}")
print(f"DEBUG: Available files/folders here: {os.listdir(project_root)}")
print("-" * 50)
# ------------------------

import json
from src.orchestrator import agent_engine

def run_evaluation():
    print("🚀 Initializing Self-Healing Agent Benchmarking Engine...\n")
    
    # 1. Load our test problem
    problem_path = os.path.join("tests", "problem_set.json")
    if not os.path.exists(problem_path):
        print(f"❌ Error: Could not find {problem_path}")
        return
        
    with open(problem_path, "r", encoding="utf-8") as f:
        problems = json.load(f)
    
    # 2. Extract our target challenge
    target_problem = problems[0]
    print(f"📋 Current Challenge: {target_problem['title']}")
    print(f"💡 Instruction: {target_problem['prompt']}\n")
    print("-" * 60)

    # 3. Initialize our LangGraph starting state
    initial_state = {
        "messages": [],
        "current_problem_id": target_problem["id"],
        "generated_code": "",
        "retry_count": 0,
        "is_complete": False
    }

    # 4. Fire up the orchestration engine loop stream
    print("🤖 Processing Agent Flow Nodes...")
    
    # We pass a prompt describing the issue to jumpstart the messages list
    initial_state["messages"].append(
        {"role": "user", "content": f"Problem Statement:\n{target_problem['prompt']}"}
    )

    # Execute the graph synchronously
    final_output = agent_engine.invoke(initial_state)

    print("-" * 60)
    print("🏁 WORKFLOW COMPLETION REPORT")
    print("-" * 60)
    print(f"📊 Final Success Status : {final_output.get('is_complete', False)}")
    print(f"🔄 Total Repair Cycles   : {final_output.get('retry_count', 0)}")
    
    # Print out the code that actually passed the sandbox validation
    if final_output.get("is_complete", False):
        print("\n✅ Verified Working Script Code:")
        print(final_output.get("generated_code"))
    else:
        print("\n❌ Pipeline Failed to self-heal within the retry budget limit.")

if __name__ == "__main__":
    run_evaluation()