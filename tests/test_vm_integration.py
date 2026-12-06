"""End-to-end test for the Arch Linux VM compression workflow.

The test is opt-in because it needs KVM, QEMU, Ansible, and an Arch Linux
base image. Run it with::

    RUN_VM_INTEGRATION=1 poetry run python -m unittest \
        tests.test_vm_integration -v
"""

import csv
import json
import os
import shutil
import signal
import socket
import subprocess
import time
import unittest
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_CSV = PROJECT_ROOT / "results" / "compression_results.csv"
VM_LOG = PROJECT_ROOT / ".vm" / "qemu-integration.log"
ANSIBLE_LOG = PROJECT_ROOT / ".vm" / "ansible-integration.log"
VM_ADDRESS = ("127.0.0.1", 2222)
EXPECTED_ALGORITHMS = {"lzma2", "gzip", "bzip2", "lz4"}
EXPECTED_FIELDS = [
    "original_file",
    "corpus",
    "split",
    "algorithm",
    "original_size_bytes",
    "compressed_size_bytes",
    "size_reduction_percent",
    "compression_time_seconds",
    "timed_runs",
    "warmup_runs",
    "parameters",
    "compressed_file",
]


def vm_port_is_open() -> bool:
    """Return whether the VM's forwarded SSH port accepts connections."""
    try:
        with socket.create_connection(VM_ADDRESS, timeout=0.5):
            return True
    except OSError:
        return False


@unittest.skipUnless(
    os.environ.get("RUN_VM_INTEGRATION") == "1",
    "set RUN_VM_INTEGRATION=1 to run the QEMU/Ansible integration test",
)
class VmMeasurementIntegrationTest(unittest.TestCase):
    """Start the VM, benchmark it through Ansible, and inspect the host CSV."""

    def setUp(self) -> None:
        missing = [
            command
            for command in ("qemu-system-x86_64", "qemu-img", "ansible-playbook")
            if shutil.which(command) is None
        ]
        if missing:
            self.skipTest("Missing required commands: " + ", ".join(missing))

        self.vm_process: subprocess.Popen[bytes] | None = None
        self.log_file = None
        self.addCleanup(self.stop_vm)

        # Removing the old file makes the assertion prove that the guest wrote
        # a new CSV through the virtio 9p mount.
        OUTPUT_CSV.unlink(missing_ok=True)

        if not vm_port_is_open():
            VM_LOG.parent.mkdir(parents=True, exist_ok=True)
            self.log_file = VM_LOG.open("wb")
            self.vm_process = subprocess.Popen(
                [str(PROJECT_ROOT / "run-vm.sh")],
                cwd=PROJECT_ROOT,
                stdout=self.log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            self.wait_for_vm()
        else:
            print("Reusing the VM already listening on 127.0.0.1:2222")

    def stop_vm(self) -> None:
        """Stop QEMU when this test started it and close its log file."""
        if self.vm_process is not None and self.vm_process.poll() is None:
            try:
                os.killpg(self.vm_process.pid, signal.SIGTERM)
                _ = self.vm_process.wait(timeout=15)
            except OSError, subprocess.TimeoutExpired:
                try:
                    os.killpg(self.vm_process.pid, signal.SIGKILL)
                except OSError:
                    pass
                _ = self.vm_process.wait(timeout=5)
        if self.log_file is not None:
            self.log_file.close()
            self.log_file = None

    def wait_for_vm(self) -> None:
        """Wait for QEMU's forwarded port, failing quickly if QEMU exits."""
        assert self.vm_process is not None
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            if self.vm_process.poll() is not None:
                self.fail(
                    f"QEMU exited before opening its SSH port.\n{self.log_tail()}"
                )
            if vm_port_is_open():
                return
            time.sleep(2)
        self.fail(f"VM SSH port did not open within five minutes.\n{self.log_tail()}")

    def log_tail(self) -> str:
        """Return the last lines of the QEMU log for a useful failure message."""
        if not VM_LOG.exists():
            return "No QEMU log was created."
        lines = VM_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-40:])

    def ansible_log_tail(self) -> str:
        """Return the last lines of the Ansible log for a failure message."""
        if not ANSIBLE_LOG.exists():
            return "No Ansible log was created."
        lines = ANSIBLE_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-80:])

    def test_measurement_csv_is_written_on_the_host(self) -> None:
        """Ansible runs the moved script and its CSV appears in host results."""
        _ = subprocess.run(
            [str(PROJECT_ROOT / "bootstrap-ssh.sh")],
            cwd=PROJECT_ROOT,
            check=True,
            timeout=360,
            stdin=subprocess.DEVNULL,
        )

        extra_vars = json.dumps(
            {
                "run_benchmark": True,
                # One timed run is enough to exercise the complete workflow.
                "benchmark_runs": 1,
                "benchmark_warmups": 0,
            }
        )
        # Ansible refuses to use non-blocking stdio. A regular log file also
        # keeps the benchmark's output available if the task fails.
        with ANSIBLE_LOG.open("wb") as log_file:
            result = subprocess.run(
                [
                    "ansible-playbook",
                    "playbook.yml",
                    "--extra-vars",
                    extra_vars,
                ],
                cwd=PROJECT_ROOT,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                timeout=1800,
                check=False,
            )
        if result.returncode != 0:
            self.fail(
                "ansible-playbook failed with exit code {result.returncode}.\n{self.ansible_log_tail()}"
            )

        self.assertTrue(
            OUTPUT_CSV.is_file(),
            f"The guest did not write {OUTPUT_CSV} through the shared mount",
        )
        with OUTPUT_CSV.open(newline="", encoding="utf-8") as csv_file:
            reader = csv.DictReader(csv_file)
            rows = list(reader)

        self.assertEqual(reader.fieldnames, EXPECTED_FIELDS)
        self.assertGreater(len(rows), 0)
        self.assertEqual({row["algorithm"] for row in rows}, EXPECTED_ALGORITHMS)

        input_files = [
            path
            for path in (PROJECT_ROOT / "Corpus").rglob("*.txt")
            if path.name.endswith(("-dev.txt", "-test.txt", "-train.txt"))
        ]
        self.assertEqual(len(rows), len(input_files) * len(EXPECTED_ALGORITHMS))
        self.assertEqual(
            Counter(row["original_file"] for row in rows),
            Counter(
                {
                    path.relative_to(PROJECT_ROOT).as_posix(): len(EXPECTED_ALGORITHMS)
                    for path in input_files
                }
            ),
        )


if __name__ == "__main__":
    unittest.main()
