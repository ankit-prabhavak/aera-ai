"""List models the configured provider currently offers, free ones first.

Free tiers come and go, so pick models from this output and put them in LLM_MODEL,
LLM_FAST_MODEL and LLM_FALLBACK_MODELS rather than assuming a model stays available.

    python -m app.llm.discover
"""

import asyncio
import sys

from app.core.config import get_settings
from app.llm.base import LLMError
from app.llm.factory import build_provider


async def _main() -> int:
    provider = build_provider(get_settings())
    if provider is None:
        print("No LLM provider is configured (set the provider's API key).", file=sys.stderr)
        return 1
    try:
        models = await provider.list_models()
    except LLMError as exc:
        print(f"Could not list models: {exc.user_message}", file=sys.stderr)
        return 1
    for info in sorted(models, key=lambda m: (m.free is not True, m.id)):
        label = {True: "free", False: "paid", None: "?"}[info.free]
        print(f"{label:5} {info.id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
