# Self-Healing Code Agent

A benchmarking harness for a self-healing coding agent built with **LangGraph**. Given a problem statement, the agent generates a Python script using Gemini, executes it inside an isolated Docker sandbox, and — if the script crashes or times out — automatically feeds the error back to the model and retries with a repair-focused prompt, up to a fixed retry budget.

## How It Works

The core loop is modeled as a state graph with two nodes:

```
                ┌─────────────────┐
   entry ─────▶ │  generate_code   │
                └────────┬─────────┘
                         │
                         ▼
                ┌─────────────────┐
                │  execute_code    │
                └────────┬─────────┘
                         │
              ┌──────────┴──────────┐
              ▼                     ▼
        success / retries      failure, retries
        exhausted → END        remaining → back to
                                generate_code
```

1. **`generate_code`** — Calls Gemini to produce a Python script. On the first attempt it uses a "write from scratch" prompt; on every retry after that, it switches to a "repair" prompt so the model reasons about the previous failure instead of starting over blind.
2. **`execute_code`** — Runs the generated script inside a locked-down Docker container (no network access, memory/CPU limits, read-only filesystem) and captures stdout, stderr, and exit status.
3. **Routing** — If the script ran successfully, the graph ends. If it failed and retries remain, execution loops back to `generate_code`. If the retry budget (default: 3) is exhausted, the graph ends and the run is reported as failed.

All of this state — conversation history, current problem, latest generated code, and retry count — lives in a single shared `AgentState` object that every node reads from and writes back to.

## Project Structure

```
.
├── main.py                    # Entry point: loads a problem and runs the agent graph
├── config/
│   └── settings.py            # Environment/config values (e.g. GEMINI_API_KEY)
├── src/
│   ├── orchestrator.py        # LangGraph node definitions, routing logic, graph assembly
│   ├── sandbox.py             # DockerSandbox: isolated code execution
│   ├── state.py                # AgentState: the shared state schema for the graph
│   └── prompts.py             # CODE_GENERATOR_PROMPT and CODE_HEALER_PROMPT
└── tests/
    └── problem_set.json       # Benchmark problems the agent is evaluated against
```

## Requirements

- Python 3.11+
- [Docker](https://www.docker.com/) installed and running locally (the sandbox connects to the Docker daemon via `docker.from_env()`)
- A Gemini API key
- Python dependencies (add these to `requirements.txt` if not already present):
  - `langgraph`
  - `langchain-core`
  - `langchain-google-genai`
  - `pydantic`
  - `docker`

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Make sure Docker Desktop (or the Docker daemon) is running. The sandbox will raise an error at startup if it can't connect.
3. Set your Gemini API key in `config/settings.py` or via environment variable, depending on how `Settings.GEMINI_API_KEY` is wired up in your config.
4. Add or edit benchmark problems in `tests/problem_set.json`. Each problem should include at least `id`, `title`, and `prompt` fields.

## Usage

Run the evaluation script from the project root:

```bash
python main.py
```

This will:
1. Load the first problem from `tests/problem_set.json`.
2. Kick off the LangGraph agent with that problem as the initial user message.
3. Print each phase of execution as it happens, including retry attempts if the generated code fails.
4. Report the final outcome — whether the agent succeeded, how many repair cycles it took, and the final working code (if successful).

## Sandbox Security Notes

Generated code is never executed on the host machine. Every run happens inside a disposable Docker container with:

- **`network_mode="none"`** — no internet or network access, so generated code can't make external calls.
- **`mem_limit="128m"`** — capped memory to prevent runaway allocations from affecting the host.
- **`nano_cpus=1000000000`** — capped to 1 CPU core to prevent busy-loops from starving other processes.
- **`read_only=True`** — the container's filesystem is read-only, so the script can't modify anything beyond its own process memory.
- **A hard timeout** — if a script hangs (e.g. an infinite loop), it's killed after `timeout_seconds` (default: 5s) and treated as a failed attempt.

Containers are removed after every run, successful or not, so no state persists between attempts.

## Retry Behavior

- The agent is allowed up to **3 repair attempts** per problem (configurable via the circuit breaker check in `route_after_execution`).
- On each retry, the model sees the full conversation history — including its own prior reasoning and the sandbox's error output — so it can iteratively debug rather than regenerating from scratch each time.
- If all retries are exhausted without a successful run, the graph terminates and the run is reported as failed.

## Extending This Project

- **Multiple problems**: `main.py` currently only evaluates `problems[0]`. Wrap the evaluation logic in a loop over the full problem set to benchmark across multiple test cases and aggregate pass/fail rates.
- **Different models**: swap out `ChatGoogleGenerativeAI` in `orchestrator.py` for another LangChain-compatible chat model if you want to benchmark different LLM backends.
- **Adjustable retry budget**: the `>= 3` check in `route_after_execution` can be pulled into `config/settings.py` if you want to tune it without touching orchestration code.