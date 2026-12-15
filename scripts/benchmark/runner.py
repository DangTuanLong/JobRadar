"""3-Way Ablation Study runner (Dense-Only vs Hybrid RRF vs JobRadar Full)."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from . import BACKEND_DIR, ROOT_DIR
from .dataset import BENCHMARK_DATASET
from .helpers import append_checkpoint, load_completed_checkpoints
from .live_executor import run_single_cv_live
from .metrics import aggregate_experiment_metrics
from .offline_sim import run_single_cv_offline

logger = logging.getLogger("benchmark.runner")

DEFAULT_OUTPUT_DIR = ROOT_DIR / "scripts" / "output" / "benchmark"
DEFAULT_DELAY_SECONDS = 4.0

__all__ = [
    "DEFAULT_DELAY_SECONDS",
    "DEFAULT_OUTPUT_DIR",
    "append_checkpoint",
    "run_benchmark",
]


async def run_benchmark(
    *,
    mode: str = "offline",
    limit: int | None = None,
    delay_seconds: float = DEFAULT_DELAY_SECONDS,
    resume: bool = False,
    extraction_model: str | None = None,
    matching_model: str | None = None,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    checkpoint_path: Path | None = None,
) -> dict[str, Any]:
    """Execute the 3-way Ablation Study across the dataset with pacing and checkpointing."""
    specs = BENCHMARK_DATASET[:limit] if limit is not None else BENCHMARK_DATASET
    active_ckpt = checkpoint_path
    if active_ckpt is None and mode == "live":
        active_ckpt = output_dir / "checkpoint.jsonl"

    completed_map: dict[str, dict[str, Any]] = {}
    if active_ckpt is not None:
        if resume:
            completed_map = load_completed_checkpoints(active_ckpt, mode)
            if completed_map:
                logger.info(
                    "Resuming from checkpoint: %d 3-way CV(s) already completed.",
                    len(completed_map),
                )
        elif active_ckpt.exists():
            active_ckpt.unlink()

    records: list[dict[str, Any]] = []
    for idx, spec in enumerate(specs):
        if spec.cv_id in completed_map:
            logger.info("[%d/%d] Skipping completed CV '%s'.", idx + 1, len(specs), spec.cv_id)
            records.append(completed_map[spec.cv_id])
            continue

        logger.info(
            "[%d/%d] Running 3-way %s benchmark for '%s'...",
            idx + 1,
            len(specs),
            mode,
            spec.cv_id,
        )
        try:
            if mode == "live":
                record = await run_single_cv_live(
                    spec, extraction_model=extraction_model, matching_model=matching_model
                )
            else:
                record = run_single_cv_offline(spec, idx)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — isolate batch CV failure and continue
            logger.error("Benchmark failed for '%s': %s", spec.cv_id, exc)
            record = {
                "cv_id": spec.cv_id,
                "domain": spec.domain,
                "expected_level": spec.expected_level,
                "mode": mode,
                "status": "failed",
                "error": str(exc)[:300],
            }

        records.append(record)
        if active_ckpt is not None:
            append_checkpoint(active_ckpt, record)

        if mode == "live" and delay_seconds > 0 and idx < len(specs) - 1:
            logger.info("Pacing %.1fs before next CV to protect free-tier RPM...", delay_seconds)
            await asyncio.sleep(delay_seconds)

    if mode == "live":
        load_dotenv(ROOT_DIR / ".env", override=False)
        from app.core.config import settings

        ext_name = extraction_model or settings.GEMINI_MODEL_EXTRACTION
        match_name = matching_model or settings.GEMINI_MODEL_MATCHING
    else:
        ext_name, match_name = "offline-simulated", "offline-simulated"

    summary = aggregate_experiment_metrics(records)
    if summary.get("completed_cvs", 0) > 0:
        logger.info(
            "Explainability Audit (Full Top-5): Citation=%.1f%% | Faithfulness=%.1f%% | "
            "Specificity=%.1f%%",
            summary.get("full_citation_coverage_rate", 0.0) * 100,
            summary.get("full_evidence_faithfulness_rate", 0.0) * 100,
            summary.get("full_specificity_pass_rate", 0.0) * 100,
        )

    return {
        "timestamp_utc": datetime.now(tz=UTC).isoformat(),
        "mode": mode,
        "backend_dir": str(BACKEND_DIR),
        "extraction_model": ext_name,
        "matching_model": match_name,
        "summary": summary,
        "records": records,
    }
