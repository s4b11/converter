"""Hands per-file conversion tasks to a worker pool.

- local: a multiprocessing pool of spawned processes. `maxtasksperchild` recycles each process
  after N files, which returns memory to the OS after large conversions.
- modal: each task is spawned as a Modal function call; Modal scales containers and enforces
  per-container memory and time limits.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
from typing import Protocol

from .config import Settings

log = logging.getLogger("converter.dispatch")

MODAL_APP_NAME = "converter"
MODAL_FUNCTION_NAME = "process_item"


class Dispatcher(Protocol):
    def submit(self, job_id: str, file_id: str) -> None: ...
    def close(self) -> None: ...


class LocalDispatcher:
    def __init__(self, settings: Settings) -> None:
        from . import worker

        # "spawn" gives every worker a clean interpreter, which avoids copying server state and
        # threads into the child processes (fork is unsafe once FastAPI's threads exist).
        ctx = mp.get_context("spawn")
        self._pool = ctx.Pool(
            processes=settings.workers,
            initializer=worker.init_worker,
            initargs=(settings,),
            maxtasksperchild=settings.max_tasks_per_child,
        )
        log.info("local worker pool started with %d processes", settings.workers)

    def submit(self, job_id: str, file_id: str) -> None:
        from . import worker

        # Results are persisted by the worker itself, so the async result is not awaited here.
        # Errors that escape process_item (e.g. a crashed worker) surface through the stale-item check.
        self._pool.apply_async(worker.process_item, (job_id, file_id))

    def close(self) -> None:
        self._pool.close()
        self._pool.join()


class ModalDispatcher:
    def __init__(self) -> None:
        import modal

        self._fn = modal.Function.from_name(MODAL_APP_NAME, MODAL_FUNCTION_NAME)

    def submit(self, job_id: str, file_id: str) -> None:
        self._fn.spawn(job_id, file_id)

    def close(self) -> None:
        return None


def make_dispatcher(settings: Settings) -> Dispatcher:
    if settings.dispatch_mode == "modal":
        return ModalDispatcher()
    return LocalDispatcher(settings)
