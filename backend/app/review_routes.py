from threading import BoundedSemaphore
from uuid import UUID

from fastapi import APIRouter, HTTPException

from .contracts import (
    PacketReview,
    PreflightStatus,
    ReviewDecisionInput,
    UploadedDocument,
)
from .review import review_packet
from .storage import ReviewAlreadyDecided, Storage


def register_review_routes(router: APIRouter, storage: Storage) -> None:
    @router.get("/projects/{project_id}/documents")
    def documents(project_id: UUID, offset: int = 0) -> list[UploadedDocument]:
        if not 0 <= offset <= 2**63 - 1:
            raise HTTPException(422, "Document offset is out of range.")
        if not storage.has_project(project_id):
            raise HTTPException(404, "Project not found.")
        return storage.list_documents(project_id, offset)

    review_slots = BoundedSemaphore(2)
    review_path = "/projects/{project_id}/documents/{document_id}/review"

    @router.get(f"{review_path}/status")
    def preflight_status(project_id: UUID, document_id: UUID) -> PreflightStatus:
        status = storage.preflight_status(project_id, document_id)
        if status is None:
            raise HTTPException(404, "Document not found for this project.")
        return status

    @router.get(review_path)
    def current_review(project_id: UUID, document_id: UUID) -> PacketReview:
        current = storage.get_review(project_id, document_id)
        if current is None:
            raise HTTPException(404, "No review is available for this document.")
        return current

    @router.post(review_path)
    def run_review(project_id: UUID, document_id: UUID) -> PacketReview:
        existing = storage.get_review(project_id, document_id)
        if existing:
            return existing
        if not review_slots.acquire(blocking=False):
            raise HTTPException(429, "PDF review is busy. Try again shortly.")
        try:
            project = storage.get_project(project_id)
            payload = storage.document_payload(project_id, document_id)
            if project is None or payload is None:
                raise HTTPException(404, "Document not found for this project.")
            storage.save_review(review_packet(project, document_id, payload))
            return current_review(project_id, document_id)
        finally:
            review_slots.release()

    @router.post(f"{review_path}/decision")
    def record_decision(
        project_id: UUID, document_id: UUID, submission: ReviewDecisionInput,
    ) -> PacketReview:
        review = current_review(project_id, document_id)
        try:
            storage.save_decision(review.id, submission)
        except ReviewAlreadyDecided as error:
            raise HTTPException(409, "This review already has a recorded decision.") from error
        return current_review(project_id, document_id)
