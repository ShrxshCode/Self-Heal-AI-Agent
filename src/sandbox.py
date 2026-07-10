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
            # Initialize the client by automatically talking to the local Docker daemon
            self.client = docker.from_env()
        except Exception as e:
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
        # Create a secure, temporary directory on the host machine to hold our script
        with tempfile.TemporaryDirectory() as temp_dir:
            host_script_path = os.path.join(temp_dir, "script.py")
            
            # Write the raw AI code to our temporary file
            with open(host_script_path, "w", encoding="utf-8") as f:
                f.write(code_string)

            # Define container resource constraints (Security & Stability Hardening)
            # We map the host's temporary folder to the container's /workspace folder
            volumes = {temp_dir: {"bind": "/workspace", "mode": "ro"}}
            command = "python /workspace/script.py"

            try:
                # Boot up the container and execute the script instantly
                container = self.client.containers.create(
                    image=self.image_name,
                    command=command,
                    volumes=volumes,
                    network_mode="none",      # AIR-GAPPED: Cut off all internet access
                    mem_limit="128m",         # RAM Cap: Kill script if it consumes > 128MB
                    nano_cpus=1000000000,     # CPU Cap: Limit to exactly 1 CPU core
                    read_only=True            # Hardened: Prevent script from modifying its own container root OS
                )

                container.start()

                # Set up our system watchdog timer to catch infinite loops
                try:
                    result = container.wait(timeout=self.timeout_seconds)
                    exit_code = result.get("StatusCode", 1)
                    timed_out = False
                except (docker.errors.ContainerError, TimeoutError) as e:
                    # Watchdog fired! The code is stuck in an infinite loop. Kill it.
                    container.kill()
                    exit_code = -1
                    timed_out = True

                # Extract terminal text streams
                stdout_bytes = container.logs(stdout=True, stderr=False)
                stderr_bytes = container.logs(stdout=False, stderr=True)

                # Clean up the container resource completely from disk
                container.remove(force=True)

                # Decode the binary streams into human-readable text strings
                return {
                    "exit_code": exit_code,
                    "stdout": stdout_bytes.decode("utf-8", errors="replace").strip(),
                    "stderr": stderr_bytes.decode("utf-8", errors="replace").strip(),
                    "timed_out": timed_out
                }

            except Exception as e:
                return {
                    "exit_code": -2,
                    "stdout": "",
                    "stderr": f"Sandbox Runtime Exception: {str(e)}",
                    "timed_out": False
                }