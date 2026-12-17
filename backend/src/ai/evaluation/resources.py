"""Периодические измерения процесса и GPU только для локального прогона RAG."""

import asyncio
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

# Один вызов nvidia-smi читает все карты. Под WSL отдельные поля могут быть N/A.
GPU_FIELDS = {
    "index": "index",
    "utilization.gpu": "utilization_pct",
    "memory.used": "used_mib",
    "memory.total": "total_mib",
    "temperature.gpu": "temperature_c",
    "clocks.current.sm": "sm_mhz",
    "power.draw": "power_w",
    "power.limit": "power_limit_w",
    "pstate": "pstate",
}


def read_gpus() -> list[dict]:
    result = subprocess.run(
        ["nvidia-smi", "--query-gpu=" + ",".join(GPU_FIELDS), "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=2, check=True,
    )
    devices = []
    for line in result.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != len(GPU_FIELDS):
            continue
        device = {}
        for name, value in zip(GPU_FIELDS.values(), fields, strict=True):
            try:
                device[name] = value if name == "pstate" else float(value)
            except ValueError:
                device[name] = None
        devices.append(device)
    return devices


def memory_usage() -> dict:
    usage = {}
    try:
        # RSS текущего процесса, без PostgreSQL и других контейнеров.
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                usage["rss_mib"] = round(int(line.split()[1]) / 1024, 1)
                break
    except (OSError, ValueError):
        pass
    cuda = getattr(sys.modules.get("torch"), "cuda", None)
    if cuda is not None and cuda.is_initialized():
        usage["torch_allocated_mib"] = round(cuda.memory_allocated() / 2**20, 1)
        usage["torch_reserved_mib"] = round(cuda.memory_reserved() / 2**20, 1)
    return usage


class ResourceMonitor:
    """Сбор идёт в фоне, в том числе во время зависшего вызова модели."""

    def __init__(self, write, interval: float = 2.0):
        self.write = write
        self.interval = interval
        self.case_id = "warmup"
        self._stop = asyncio.Event()
        self._warned = False

    async def __aenter__(self):
        self._task = asyncio.create_task(self._collect())
        return self

    async def __aexit__(self, *exc):
        self._stop.set()
        await self._task

    async def _collect(self):
        while not self._stop.is_set():
            start = perf_counter()
            row = dict(type="resources", case_id=self.case_id, at=datetime.now(timezone.utc).isoformat())
            try:
                row.update(memory_usage())
                row["gpus"] = await asyncio.to_thread(read_gpus)
                if not row["gpus"]:
                    raise ValueError("No GPU data")
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
                row["monitor_error"] = type(error).__name__
                if not self._warned:
                    print(f"Часть показателей недоступна ({type(error).__name__}). Продолжаю тест.", flush=True)
                    self._warned = True
            self.write(row)
            remaining = self.interval - (perf_counter() - start)
            if remaining > 0:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=remaining)
                except TimeoutError:
                    pass
