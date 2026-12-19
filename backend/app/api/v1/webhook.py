from fastapi import APIRouter
from fastapi import BackgroundTasks
from fastapi import Depends
from fastapi import Header
from fastapi import HTTPException
from fastapi import Request
from fastapi.responses import JSONResponse

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.session import get_db
from app.services.webhook_service import WebhookService
from app.services.webhook_service import process_pull_request_in_background
from app.utils.hmac_verify import verify_signature
from app.core.config import settings

router = APIRouter(
    prefix="/api/v1",
    tags=["Webhook"],
)


@router.post("/webhook")
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    x_github_event: str = Header(...),
    x_github_delivery: str = Header(...),
    x_hub_signature_256: str = Header(...),
):
    """
    GitHub expects a reply within about 10 seconds, but an AI review can take
    longer. So this endpoint only does the quick checks:

    1. verify the HMAC SHA-256 signature
    2. reject duplicate deliveries (idempotency on X-GitHub-Delivery)
    3. save the event

    Then it replies 202 Accepted and the review runs as a background task.
    """

    body = await request.body()

    if not verify_signature(
        body,
        x_hub_signature_256.replace("sha256=", ""),
        settings.GITHUB_SECRET,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid Signature",
        )

    payload = await request.json()

    if x_github_event == "ping":
        return {
            "status": "ok",
            "message": "Webhook verified successfully"
        }

    service = WebhookService(db)

    result = await service.register_event(
        payload,
        x_github_event,
        x_github_delivery,
    )

    if result["status"] != "accepted":
        # ignored or duplicate: nothing to process
        return result

    background_tasks.add_task(
        process_pull_request_in_background,
        payload,
    )

    return JSONResponse(
        status_code=202,
        content=result,
    )
