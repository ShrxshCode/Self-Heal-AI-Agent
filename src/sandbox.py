import os
import tempfile
import docker


class DockerSandbox:
    """
    A secure, isolated execution environment for untrusted AI-generated code.
    Runs every script inside a lightweight, resource-constrained container.
    """

    def __init__(self, image_name: str = "python:3.11-slim", timeout_seconds: int = 5):
        self.image_name = image_name
        self.timeout_seconds = timeout_seconds

        try:
            # docker.from_env() reads connection settings from the host's
            # environment (socket path, TLS certs, etc), so this works the
            # same way the `docker` CLI does without us hardcoding a host.
            self.client = docker.from_env()
        except Exception as e:
            # Fail fast and loudly here. If the daemon isn't reachable, every
            # downstream execute_code() call would fail anyway, so it's more
            # useful to surface a clear setup error immediately at
            # construction time than to let it fail confusingly later.
            raise RuntimeError(
                "CRITICAL: Could not connect to the Docker daemon!\n"
                "Ensure Docker Desktop is running on your machine before executing the script.\n"
                f"Error details: {e}"
            )

    def execute_code(self, code_string: str) -> dict:
        """
        Executes a raw string of Python code inside a secure container.
        Returns a dictionary containing: exit_code, stdout, stderr, and timed_out status.
        """
        # We write the code to a temp file rather than passing it inline as a
        # shell argument because that avoids any quoting/escaping issues with
        # special characters, and it lets us mount the file cleanly into the
        # container as a volume. TemporaryDirectory guarantees cleanup on the
        # host side even if something below raises an exception.
        with tempfile.TemporaryDirectory() as temp_dir:
            host_script_path = os.path.join(temp_dir, "script.py")

            with open(host_script_path, "w", encoding="utf-8") as f:
                f.write(code_string)

            # Mount the temp directory read-only so the container can read
            # the script but can't use this mount to write anything back out
            # to the host filesystem.
            volumes = {temp_dir: {"bind": "/workspace", "mode": "ro"}}
            command = "python /workspace/script.py"

            try:
                # We use create() + start() instead of the simpler run() call
                # because run() blocks and doesn't give us fine-grained control
                # over timeout handling and cleanup ordering the way manually
                # managing the container lifecycle does here.
                container = self.client.containers.create(
                    image=self.image_name,
                    command=command,
                    volumes=volumes,
                    network_mode="none",      # Air-gapped: no network access, so generated code can't exfiltrate data or call out to external services.
                    mem_limit="128m",         # Caps memory so a runaway allocation gets killed by Docker instead of impacting the host.
                    nano_cpus=1000000000,     # Limits CPU to 1 core so a busy-loop can't starve other processes on the host.
                    read_only=True            # Prevents the script from writing anywhere in the container's own filesystem, limiting the blast radius of malicious code.
                )

                container.start()

                # container.wait() blocks until the process exits, but a
                # generated script could contain an infinite loop, so we cap
                # how long we're willing to wait. If it's still running after
                # timeout_seconds we treat that as a failure mode in its own
                # right and kill the container rather than hanging forever.
                try:
                    result = container.wait(timeout=self.timeout_seconds)
                    exit_code = result.get("StatusCode", 1)
                    timed_out = False
                except (docker.errors.ContainerError, TimeoutError):
                    container.kill()
                    exit_code = -1
                    timed_out = True

                # Logs are pulled separately from stdout/stderr streams so we
                # can return them independently, which matters for the LLM's
                # ability to distinguish normal output from an error traceback.
                stdout_bytes = container.logs(stdout=True, stderr=False)
                stderr_bytes = container.logs(stdout=False, stderr=True)

                # Always remove the container after we're done reading logs,
                # even on success, so we don't leak stopped containers on the
                # host across repeated evaluation runs.
                container.remove(force=True)

                # errors="replace" ensures we never crash here on malformed
                # byte sequences in the script's output; we'd rather show a
                # replacement character than lose the whole result.
                return {
                    "exit_code": exit_code,
                    "stdout": stdout_bytes.decode("utf-8", errors="replace").strip(),
                    "stderr": stderr_bytes.decode("utf-8", errors="replace").strip(),
                    "timed_out": timed_out
                }

            except Exception as e:
                # Catch-all for anything that goes wrong at the Docker API
                # level itself (image missing, daemon hiccup, etc), as
                # distinct from the generated code failing. We return this in
                # the same dict shape as a normal result so callers don't
                # need a separate error-handling path.
                return {
                    "exit_code": -2,
                    "stdout": "",
                    "stderr": f"Sandbox Runtime Exception: {str(e)}",
                    "timed_out": False
                }