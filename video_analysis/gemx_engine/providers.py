"""ONNX Runtime provider selection for the local GEM-X engine."""

from __future__ import annotations

from collections.abc import Iterable


def choose_providers(available: Iterable[str]) -> list[str]:
    """Prefer Apple CoreML while retaining an explicit CPU fallback."""

    provider_set = set(available)
    selected = [
        provider
        for provider in ("CoreMLExecutionProvider", "CPUExecutionProvider")
        if provider in provider_set
    ]
    if not selected:
        raise RuntimeError("No supported ONNX Runtime provider")
    return selected
