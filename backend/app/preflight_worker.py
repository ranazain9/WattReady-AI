import logging
from asyncio import Event, wait_for
from sqlite3 import Error as StorageError

from starlette.concurrency import run_in_threadpool

from .review import review_packet
from .storage import Storage

logger = logging.getLogger("wattready.preflight")
POLL_SECONDS = 1


def process_next_preflight(storage: Storage) -> bool:
    claim = storage.claim_preflight()
    if claim is None:
        return False
    try:
        project = storage.get_project(claim.project_id)
        payload = storage.document_payload(claim.project_id, claim.document_id)
        if project is None or payload is None:
            raise ValueError("Preflight job references a missing document.")
        snapshot = review_packet(project, claim.document_id, payload)
        storage.save_review(snapshot, claim=claim)
    except Exception as error:  # noqa: BLE001
        # Keep customer data and parser output out of logs.
        logger.warning("preflight_attempt_failed (%s)", type(error).__name__)
        storage.fail_preflight(claim)
    return True


async def run_preflight_worker(storage: Storage, stop: Event) -> None:
    while not stop.is_set():
        try:
            if await run_in_threadpool(process_next_preflight, storage):
                continue
        except StorageError as error:
            logger.warning("preflight_storage_unavailable (%s)", type(error).__name__)
        try:
            await wait_for(stop.wait(), timeout=POLL_SECONDS)
        except TimeoutError:
            continue
