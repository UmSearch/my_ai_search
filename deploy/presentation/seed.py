import json
import secrets
import shutil
from pathlib import Path

from src.models.enums import Role, Status, UserRole
from src.schemas.conversations import ConversationAddSchema
from src.schemas.documents import DocumentAddSchema
from src.schemas.escalations import EscalationAddSchema
from src.schemas.messages import MessageAddSchema
from src.schemas.users import UserAdd
from src.services.auth import AuthService


async def seed_examples(db):
    password = Path("/secrets/presenter/password").read_text().strip()
    for email, role, secret in [
        ("presenter@example.com", UserRole.admin, password),
        ("cashier@example.com", UserRole.kassir, secrets.token_hex(32)),
    ]:
        user = await db.users.add(UserAdd(email=email, role=role, hashed_password=AuthService().hash_password(secret)))
        if role == UserRole.admin:
            presenter_id = user.id

    # Provide a quality-review example even if every live question finds an answer.
    question = "Учебный пример: какой срок обслуживания у кассы в магазине на Садовой?"
    conversation = await db.conversations.add(ConversationAddSchema())
    await db.conversations.save_state(conversation.id, {"_chat_owner": presenter_id})
    await db.messages.add(MessageAddSchema(conversation_id=conversation.id, role=Role.user, content=question))
    await db.messages.add(MessageAddSchema(conversation_id=conversation.id, role=Role.assistant,
        content="В руководствах нет условий обслуживания отдельного магазина.",
        response_meta={"status": "not_found", "question": question}))
    await db.escalations.add(EscalationAddSchema(conversation_id=conversation.id, question=question,
        reason="Пример для обучения обработке обращений.", status=Status.pending))


async def seed_knowledge(db):
    from src.ai.ingestion import customer
    from src.api.dependencies import build_admin_indexer

    sources = [line.strip() for line in (customer.ROOT / "knowledge_urls.txt").read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
    atol_url, = [url for url in sources if url.lower().endswith(".pdf")]
    pirit = Path("/presentation/manuals/pirit-2f-manual.pdf")
    failures = await customer.download([url for url in sources if url != atol_url], pirit if pirit.is_file() else None)
    documents = json.loads((customer.ASSETS / "documents.json").read_text(encoding="utf-8"))

    # Use the reviewed manual shipped in Git, even when the publisher is unavailable.
    filename = "cc17e6a85892bc06be4ecc1f707b398fab27f7c58db081588c176f456815bb40.pdf"
    manual = customer.ASSETS / filename
    shutil.copyfile("/manuals/atol.pdf", manual)
    documents.extend(customer.pdf_documents(manual, atol_url, "АТОЛ", ["FPrint-22ПТК"], "5.0"))
    (customer.ASSETS / "documents.json").write_text(json.dumps(documents, ensure_ascii=False), encoding="utf-8")
    if not documents:
        raise RuntimeError("No knowledge documents to index.")
    indexer = build_admin_indexer(db)
    for raw in documents:
        document = DocumentAddSchema.model_validate(raw)
        if await db.documents.get_one_or_none(source_url=document.source_url):
            continue  # Keep edits and archive decisions made during the presentation.
        saved = await db.documents.add(document)
        await indexer.index_document(saved)
        await db.commit()
    print(f"Knowledge ready: {len(documents)} source entries, {failures} unavailable URLs.", flush=True)
    if failures:
        print("See data/knowledge_assets/failures.json. Run sync-knowledge to retry missing URLs.", flush=True)
