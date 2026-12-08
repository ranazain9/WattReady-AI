import re
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .contracts import UploadedDocument
from .storage import Storage

PDF_HEADER = re.compile(rb"%PDF-[12]\.[0-9][\r\n]")


async def receive_pdf(
    request: Request, project_id: UUID, storage: Storage, max_bytes: int
) -> UploadedDocument:
    if not await run_in_threadpool(storage.has_project, project_id):
        raise HTTPException(404, "Project not found.")
    if request.headers.get("content-type", "").strip().lower() != "application/pdf":
        raise HTTPException(415, "Send a PDF as the request body with Content-Type application/pdf.")
    if request.headers.get("content-encoding", "identity").strip().lower() != "identity":
        raise HTTPException(415, "Compressed request bodies are unsupported.")

    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal():
            raise HTTPException(400, "Invalid Content-Length.")
        # Compare decimal strings before converting arbitrary client input to an integer.
        digits = length.lstrip("0")
        limit = str(max_bytes)
        if len(digits) > len(limit) or (len(digits) == len(limit) and digits > limit):
            raise HTTPException(413, "PDF exceeds the upload size limit.")

    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > max_bytes:
            raise HTTPException(413, "PDF exceeds the upload size limit.")
        payload.extend(chunk)

    if not PDF_HEADER.match(payload):
        raise HTTPException(415, "The upload is missing a PDF header.")

    document = UploadedDocument(
        id=uuid4(),
        project_id=project_id,
        media_type="application/pdf",
        size_bytes=len(payload),
        sha256=sha256(payload).hexdigest(),
        status="quarantined",
        uploaded_at=datetime.now(UTC),
    )
    await run_in_threadpool(storage.store_document, document, payload)
    return document
