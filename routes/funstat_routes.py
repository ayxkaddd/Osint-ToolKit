import logging
import re
import os
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from typing import Optional
from services.funstat_service import FunstatService
from models.funstat_models import (
    CombinedUserHistory,
    MessageContext,
    ResolvedUser,
    ThumbnailResult,
    UserStatsMin,
    UserStats,
    UsrChatInfo,
    UCommonGroupInfo,
    StickerInfo,
    UsernameUsageModel,
    GroupMember,
    ChatInfoExt
)
from services.telethon_media_service import FULL_MEDIA_DIR, THUMBNAIL_DIR, MediaUnavailable, TelethonMediaService
from utils.telegram_client import TelegramNotAuthorized
from services import tme_service

from utils.config import get_setting
from utils.investigation_decorator import save_investigation
from utils.errors import fail

logger = logging.getLogger(__name__)

funstat_service = FunstatService()

# Telegram keys are read by utils.telegram_client when the client is first used
telethon_service = TelethonMediaService(
    api_id=0,
    api_hash="",
    phone=get_setting("TG_PHONE_NUMBER") or ""
)

user_router = APIRouter(prefix="/funstat/users", tags=["Users"])
group_router = APIRouter(prefix="/funstat/groups", tags=["Groups"])
search_router = APIRouter(prefix="/funstat/search", tags=["Search"])
media_router = APIRouter(prefix="/funstat/media", tags=["Media"])
bot_router = APIRouter(prefix="/funstat/bot", tags=["Bot"])


@bot_router.get("/balance")
def funstat_balance():
    """Balance from the latest Funstat response (null until a request is made)."""
    from services.funstat_service import last_tech
    return {"balance": last_tech.get("balance"), "last_cost": last_tech.get("last_cost"),
            "endpoint": last_tech.get("endpoint")}

# ==================== USER ROUTES ====================

@user_router.get("/basic_info_by_id")
@save_investigation(service_name="funstat", method_name="lookup_user", skip_if=lambda users: not users)
async def get_user_basic_info_by_id(
    id: list[int] = Query(...)
) -> list[ResolvedUser]:
    """Get user info by telegram ID. Cost 0.10 per success found user info"""
    return await funstat_service.get_user_basic_info_by_id(id)

@user_router.get("/resolve_username")
@save_investigation(service_name="funstat", method_name="lookup_user", skip_if=lambda users: not users)
async def resolve_username(
    name: list[str] = Query(...)
) -> list[ResolvedUser]:
    """Resolve username to user info. Cost 0.10 per success"""
    return await funstat_service.resolve_username(name)

@user_router.get("/tme_profile")
@save_investigation(service_name="funstat", method_name="tme_profile")
async def get_tme_profile(username: str = Query(..., description="Telegram username or t.me link")):
    """Public name, bio and avatar from the t.me preview page (free, no login)."""
    try:
        return await tme_service.fetch_profile(username)
    except tme_service.TmeError as e:
        raise HTTPException(status_code=400 if "valid" in str(e) else 502, detail=str(e)) from e

@user_router.get("/{user_id}/stats_min")
@save_investigation(service_name="funstat", method_name="stats_min")
async def get_user_stats_min(user_id: int) -> UserStatsMin:
    """Get basic user stats (FREE)"""
    return await funstat_service.get_user_stats_min(user_id)

@user_router.get("/{user_id}/stats")
@save_investigation(service_name="funstat", method_name="stats")
async def get_user_stats(user_id: int) -> UserStats:
    """Get full user stats (COST: 1)"""
    return await funstat_service.get_user_stats(user_id)

@user_router.get("/{user_id}/groups")
@save_investigation(service_name="funstat", method_name="groups")
async def get_user_groups(user_id: int) -> list[UsrChatInfo]:
    """Get user's groups (COST: 5)"""
    return await funstat_service.get_user_groups(user_id)

@user_router.get("/{user_id}/groups_count")
async def get_user_groups_count(
    user_id: int,
    onlyMsg: bool = True
) -> int:
    """Get total count of user's groups (FREE)"""
    return await funstat_service.get_user_groups_count(user_id, onlyMsg)

@user_router.get("/{user_id}/messages_count")
async def get_user_messages_count(user_id: int) -> int:
    """Get total count of user's messages (FREE)"""
    return await funstat_service.get_user_messages_count(user_id)

@user_router.get("/{user_id}/messages")
@save_investigation(service_name="funstat", method_name="messages")
async def get_user_messages(
    user_id: int,
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100),
    group_id: Optional[int] = None,
    text_contains: Optional[str] = None,
    media_code: Optional[int] = None
):
    """
    Get user messages with optional filters
    COST: 10 per user if found and user has MORE THAN 100 messages
    """
    return await funstat_service.get_user_messages(
        user_id=user_id,
        page=page,
        page_size=pageSize,
        group_id=group_id,
        text_contains=text_contains,
        media_code=media_code
    )

@user_router.get("/{user_id}/messages/all")
@save_investigation(service_name="funstat", method_name="all_messages")
async def get_all_user_messages(
    user_id: int,
    group_id: Optional[int] = None,
    text_contains: Optional[str] = None,
    media_code: Optional[int] = None,
    max_messages: Optional[int] = None
):
    """
    Get ALL user messages by fetching all pages
    COST: 10 per user if found and user has MORE THAN 100 messages
    """
    return await funstat_service.get_all_user_messages(
        user_id=user_id,
        group_id=group_id,
        text_contains=text_contains,
        media_code=media_code,
        max_messages=max_messages
    )

@user_router.get("/{user_id}/user_names_history")
@save_investigation(service_name="funstat", method_name="names_and_usernames_history")
async def get_user_names_and_usernames_history(
    user_id: int,
) -> list[CombinedUserHistory]:
    """Get user's name and @username history (COST: 6)"""

    names_history = await funstat_service.get_user_names_history(user_id)
    usernames_history = await funstat_service.get_user_usernames_history(user_id)

    combined_history = [
        CombinedUserHistory(
            value=item.name,
            type="name",
            date_time=item.date_time,
        )
        for item in names_history
    ] + [
        CombinedUserHistory(
            value=item.name,
            type="username",
            date_time=item.date_time,
        )
        for item in usernames_history
    ]

    return sorted(combined_history, key=lambda x: x.date_time)

@user_router.get("/{user_id}/common_groups_stat")
@save_investigation(service_name="funstat", method_name="common_groups_stat")
async def get_user_common_groups_stat(user_id: int) -> list[UCommonGroupInfo]:
    """Get users who share common groups (COST: 5)"""
    return await funstat_service.get_user_common_groups_stat(user_id)

@user_router.get("/reputation")
@save_investigation(service_name="funstat", method_name="reputation")
async def get_user_reputation(id: int = Query(...)) -> dict:
    """Get user reputation information (FREE)"""
    return await funstat_service.get_user_reputation(id)

@user_router.get("/{user_id}/stickers")
async def get_user_stickers(user_id: int) -> list[StickerInfo]:
    """Get sticker packs created by user (COST: 1 if found)"""
    return await funstat_service.get_user_stickers(user_id)

@user_router.get("/username_usage")
@save_investigation(service_name="funstat", method_name="username_usage")
async def search_username_usage(username: str = Query(...)) -> UsernameUsageModel:
    """Search username usage across users and groups (COST: 0.1)"""
    return await funstat_service.search_username_usage(username)

# ==================== GROUP ROUTES ====================

# Static paths must be registered before the /{group_id} catch-all so they
# are not shadowed by the dynamic segment.
@group_router.get("/common_groups")
@save_investigation(service_name="funstat", method_name="common_groups")
async def get_common_groups(
    id: list[int] = Query(...)
) -> list[ChatInfoExt]:
    """Get common groups for specified users (COST: 0.5)"""
    return await funstat_service.get_common_groups(id)

@group_router.get("/{group_id}")
@save_investigation(service_name="funstat", method_name="lookup_group")
async def get_group_info(group_id: int) -> dict:
    """Get group basic info, links and today stats (COST: 0.01)"""
    return await funstat_service.get_group_info(group_id)

@group_router.get("/{group_id}/members")
@save_investigation(service_name="funstat", method_name="group_members")
async def get_group_members(group_id: int) -> list[GroupMember]:
    """Get group members (COST: 15)"""
    return await funstat_service.get_group_members(group_id)

# ==================== SEARCH ROUTES ====================

@search_router.get("/text")
@save_investigation(service_name="funstat", method_name="search_text")
async def search_text(
    input: str = Query(...),
    page: int = Query(1, ge=1),
    pageSize: int = Query(20, ge=1, le=100)
) -> dict:
    """Search who/when/where wrote specified text (COST: 0.1)"""
    return await funstat_service.search_text(input, page, pageSize)

# ==================== MEDIA ROUTES ====================

@media_router.get("/thumbnails/{filename}")
def get_thumbnail(filename: str):
    """Serve a generated thumbnail (behind login, unlike /static)."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.jpg", filename):
        raise HTTPException(status_code=404, detail="Not found")
    path = os.path.join(THUMBNAIL_DIR, filename)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

@media_router.get("/full")
async def get_full_media(
    chat_identifier: str = Query(..., description="Chat username (without @) or chat ID"),
    message_id: int = Query(...)
) -> dict:
    """Download a message's original photo or video through the Telegram session."""
    try:
        return await telethon_service.download_full_media(chat_identifier, message_id)
    except MediaUnavailable as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except TelegramNotAuthorized as e:
        raise HTTPException(status_code=401, detail=str(e)) from e
    except Exception as e:
        fail(f"Telegram download of {chat_identifier}/{message_id} failed", e, 502)

@media_router.get("/avatars/{filename}")
def get_avatar(filename: str):
    """Serve a saved t.me avatar (behind login)."""
    if not re.fullmatch(r"[a-z0-9_]+_[0-9a-f]{16}\.jpg", filename):
        raise HTTPException(status_code=404, detail="Not found")
    path = os.path.join(tme_service.AVATAR_DIR, filename)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

@media_router.get("/files/{filename}")
def get_media_file(filename: str):
    """Serve a downloaded original (behind login; supports range requests for video)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.(jpg|png|webp|gif|mp4|webm|mov)", filename):
        raise HTTPException(status_code=404, detail="Not found")
    path = os.path.join(FULL_MEDIA_DIR, filename)
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

@media_router.post("/thumbnail/batch")
async def create_thumbnails_batch(
    chat_identifier: str = Query(..., description="Chat username (without @) or chat ID"),
    message_ids: list[int] = Query(...)
) -> list[ThumbnailResult]:
    """Create thumbnails for multiple messages (supports username or ID)"""
    result = await telethon_service.batch_create_thumbnails(chat_identifier, message_ids)
    return result

@media_router.get("/context/message")
async def get_message_context(
    chat_identifier: str = Query(..., description="Chat username (without @) or chat ID"),
    message_id: int = Query(..., description="Target message ID"),
    context_size: int = Query(5, ge=1, le=20, description="Number of messages before and after"),
    fetch_replies: bool = Query(True, description="Fetch reply chain")
) -> MessageContext:
    """
    Get conversation context around a specific message

    Returns:
        - target_message: The requested message
        - previous_messages: Messages before target (118-122 for message 123)
        - next_messages: Messages after target (124-128 for message 123)
        - reply_chain: Messages in reply thread if target replies to something
    """
    context = await telethon_service.get_message_context(
        chat_identifier=chat_identifier,
        message_id=message_id,
        context_size=context_size,
        fetch_replies=fetch_replies
    )

    if not context:
        raise HTTPException(
            status_code=404,
            detail=f"Message {message_id} not found in chat {chat_identifier}"
        )

    return context
