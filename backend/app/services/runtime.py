from __future__ import annotations

import asyncio
from concurrent.futures import Executor
from functools import partial
from typing import Any, Callable


async def run_cpu(
    executor: Executor | None,
    function: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    if executor is None:
        return await asyncio.to_thread(function, *args, **kwargs)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(executor, partial(function, *args, **kwargs))
