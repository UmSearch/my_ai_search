from uuid import UUID
from typing import Literal
from fastapi import APIRouter, HTTPException, Query, Response
from src.api.dependencies import AdminIdDep, StaffIdDep, AdminServiceDep
from src.schemas.admin import (
    Page,
    FeedbackPage,
    UnansweredDismissRequest,
    DocumentCreate,
    DocumentPatch,
    DocumentImport,
    UserPatch,
    EscalationPatch,
)
from src.schemas.users import User
from src.schemas.conversations import ConversationSchema
from src.schemas.documents import DocumentSchema, DocumentSummary
from src.schemas.escalations import EscalationSchema
from src.schemas.messages import MessageSchema
from src.schemas.admin import UnansweredClusterSchema, AnalyticsOverviewSchema, UnansweredResolveRequest
from src.exceptions import (
    NoUserFoundException,
    NoUserFoundHTTPException,
    NoConversationFoundException,
    NoConversationFoundHTTPException,
    NoDocumentFoundException,
    NoDocumentFoundHTTPException,
    NoEscalationFoundException,
    NoEscalationFoundHTTPException,
    AdminConflictException,
    AdminConflictHTTPException,
    AdminStorageException,
    AdminStorageHTTPException,
    DocumentImportException,
    DocumentImportHTTPException,
    DocumentIndexingException,
    DocumentIndexingHTTPException,
    NotificationRetryException,
    NotificationRetryHTTPException,
    UserNotFoundException,
)

admin_router = APIRouter(prefix="/admin", tags=["Admin"])


@admin_router.get("/users", response_model=Page[User])
async def get_users(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_users(limit, offset)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/users/{user_id}", response_model=User)
async def get_user(admin_id: AdminIdDep, service: AdminServiceDep, user_id: int):
    try:
        return await service.get_user_by_id(user_id)
    except NoUserFoundException as error:
        raise NoUserFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.patch("/users/{user_id}", response_model=User)
async def update_user(
    admin_id: AdminIdDep, service: AdminServiceDep, user_id: int, data: UserPatch
):
    try:
        return await service.update_user(user_id, data, admin_id)
    except NoUserFoundException as error:
        raise NoUserFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/conversations", response_model=Page[ConversationSchema])
async def get_conversations(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_conversations(limit, offset)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/conversations/{conversation_id}", response_model=ConversationSchema)
async def get_conversation(
    admin_id: AdminIdDep, service: AdminServiceDep, conversation_id: UUID
):
    try:
        return await service.get_conversation_by_id(conversation_id)
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/escalations", response_model=Page[EscalationSchema])
async def get_escalations(
    staff_id: StaffIdDep,
    service: AdminServiceDep,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    work_status: Literal["new", "in_progress", "resolved", "closed"] | None = None,
    assigned_to_me: bool = False,
):
    try:
        return await service.get_escalations(
            limit, offset, work_status, assigned_to=staff_id if assigned_to_me else None
        )
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/escalations/{escalation_id}", response_model=EscalationSchema)
async def get_escalation(
    staff_id: StaffIdDep, service: AdminServiceDep, escalation_id: UUID
):
    try:
        return await service.get_escalation_by_id(escalation_id)
    except NoEscalationFoundException as error:
        raise NoEscalationFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/escalations/{escalation_id}/messages", response_model=Page[MessageSchema])
async def get_escalation_messages(
    staff_id: StaffIdDep,
    service: AdminServiceDep,
    escalation_id: UUID,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_escalation_messages(escalation_id, limit, offset)
    except NoEscalationFoundException as error:
        raise NoEscalationFoundHTTPException from error
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.patch("/escalations/{escalation_id}", response_model=EscalationSchema)
async def update_escalation(
    staff_id: StaffIdDep,
    service: AdminServiceDep,
    escalation_id: UUID,
    data: EscalationPatch,
):
    try:
        return await service.update_escalation(escalation_id, data)
    except NoEscalationFoundException as error:
        raise NoEscalationFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/documents", response_model=Page[DocumentSummary])
async def get_documents(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    archived: bool = False,
    q: str = Query("", max_length=512, pattern=r"^[^\x00]*$"),
):
    try:
        return await service.get_documents(limit, offset, archived, q.strip())
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/documents/{document_id}", response_model=DocumentSchema)
async def get_document(
    admin_id: AdminIdDep, service: AdminServiceDep, document_id: UUID
):
    try:
        return await service.get_document_by_id(document_id)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.patch("/documents/{document_id}", response_model=DocumentSchema)
async def update_document(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    document_id: UUID,
    data: DocumentPatch,
):
    try:
        return await service.update_document(document_id, data)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error


@admin_router.get(
    "/conversations/{conversation_id}/messages", response_model=Page[MessageSchema]
)
async def get_conversation_messages(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    conversation_id: UUID,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_messages_by_conversation_id(
            conversation_id, limit, offset
        )
    except NoConversationFoundException as error:
        raise NoConversationFoundHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/unanswered")
async def get_unanswered(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_unanswered(limit, offset)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.post("/documents", response_model=DocumentSchema, status_code=201)
async def add_document(
    admin_id: AdminIdDep, service: AdminServiceDep, data: DocumentCreate
):
    try:
        return await service.add_document(data)
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error


@admin_router.post("/documents/import", response_model=DocumentSchema, status_code=201)
async def import_document(
    admin_id: AdminIdDep, service: AdminServiceDep, data: DocumentImport
):
    try:
        return await service.import_document(data)
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error
    except DocumentImportException as error:
        raise DocumentImportHTTPException from error


@admin_router.post("/documents/{document_id}/refresh", response_model=DocumentSchema)
async def refresh_document(
    admin_id: AdminIdDep, service: AdminServiceDep, document_id: UUID
):
    try:
        return await service.refresh_document(document_id)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error
    except DocumentImportException as error:
        raise DocumentImportHTTPException from error


@admin_router.post("/documents/{document_id}/reindex", response_model=DocumentSchema)
async def reindex_document(
    admin_id: AdminIdDep, service: AdminServiceDep, document_id: UUID
):
    try:
        return await service.reindex_document(document_id)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error


@admin_router.post("/documents/{document_id}/archive", response_model=DocumentSchema)
async def archive_document(
    admin_id: AdminIdDep, service: AdminServiceDep, document_id: UUID
):
    try:
        return await service.archive_document(document_id)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error


@admin_router.post("/documents/{document_id}/restore", response_model=DocumentSchema)
async def restore_document(
    admin_id: AdminIdDep, service: AdminServiceDep, document_id: UUID
):
    try:
        return await service.restore_document(document_id)
    except NoDocumentFoundException as error:
        raise NoDocumentFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except DocumentIndexingException as error:
        raise DocumentIndexingHTTPException from error


@admin_router.post(
    "/escalations/{escalation_id}/retry-notification", response_model=EscalationSchema
)
async def retry_notification(
    admin_id: AdminIdDep, service: AdminServiceDep, escalation_id: UUID
):
    try:
        return await service.retry_notification(escalation_id)
    except NoEscalationFoundException as error:
        raise NoEscalationFoundHTTPException from error
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except NotificationRetryException as error:
        raise NotificationRetryHTTPException from error


@admin_router.get("/specialists", response_model=list[User])
async def get_specialists(staff_id: StaffIdDep, service: AdminServiceDep):
    try:
        return await service.get_specialists()
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/analytics/unanswered-clusters", response_model=Page[UnansweredClusterSchema])
async def get_unanswered_clusters(admin_id: AdminIdDep, service: AdminServiceDep, limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0)):
    try:
        return await service.get_unanswered_clusters(limit, offset)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error

@admin_router.get("/analytics/overview", response_model=AnalyticsOverviewSchema)
async def get_analytics_overview(admin_id: AdminIdDep, service: AdminServiceDep, days: int = Query(30, ge=1, le=365)):
    try:
        return await service.get_analytics_overview(days)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error

@admin_router.post("/analytics/unanswered/dismiss", status_code=204)
async def dismiss_unanswered_cluster(
    admin_id: AdminIdDep, service: AdminServiceDep, data: UnansweredDismissRequest,
) -> None:
    try:
        await service.dismiss_unanswered_cluster(data)
    except AdminConflictException as error:
        raise AdminConflictHTTPException from error
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.post("/analytics/unanswered/resolve", response_model=DocumentSchema, status_code=201)
async def resolve_unanswered_cluster(admin_id: AdminIdDep, service: AdminServiceDep, data: UnansweredResolveRequest):
    try:
        return await service.resolve_unanswered_cluster(data)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    except AdminConflictException as error: 
        raise AdminConflictHTTPException from error
    except DocumentIndexingException as error: 
        raise DocumentIndexingHTTPException from error

@admin_router.get("/notifications/summary")
async def get_notifications_summary(staff_id: StaffIdDep, service: AdminServiceDep):
    try:
        return await service.get_notifications_summary()
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error

@admin_router.get("/analytics/feedback", response_model=FeedbackPage)
async def get_feedback(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    days: int = Query(30, ge=1, le=365),
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    try:
        return await service.get_feedback(days, limit, offset)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.get("/analytics/export", response_class=Response)
async def export_analytics(
    admin_id: AdminIdDep, service: AdminServiceDep, days: int = Query(30, ge=1, le=365),
):
    try:
        content = await service.export_analytics(days)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="analytics-{days}d.xlsx"',
            "Cache-Control": "private, no-store",
        },
    )


@admin_router.get("/analytics/dashboard")
async def get_analytics_dashboard(
    admin_id: AdminIdDep,
    service: AdminServiceDep,
    days: int = Query(default=30, ge=1, le=365),
):
    try:
        return await service.get_analytics_dashboard(days)
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error


@admin_router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: int,
    admin_id: AdminIdDep,
    service: AdminServiceDep,
):
    try:
        return await service.reset_user_password(user_id)
    except UserNotFoundException:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    except AdminStorageException as error:
        raise AdminStorageHTTPException from error
