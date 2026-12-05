from datetime import datetime
from typing import Optional, Any, Literal
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

# Funstat's own names (camelCase in places) are read on the way in (validation_alias);
# the toolkit's answers and saved results always use the snake_case field names, so the
# page reads one shape whether a result is live or re-opened from an investigation.
# (A plain alias= would also rename the fields in FastAPI's answers: the page read
# snake_case and saw nothing - username usage was always "no usage found".)
class BaseSchema(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

class TechInfo(BaseSchema):
    # the API's spelling is request_cost / current_ballance (sic)
    request_cost: float = Field(default=0, validation_alias=AliasChoices("request_cost", "requestCost"))
    current_balance: float = Field(default=0, validation_alias=AliasChoices(
        "current_ballance", "current_balance", "currentBalance"))
    request_duration: str = Field(default="", validation_alias=AliasChoices("request_duration", "requestDuration"))

class ChatInfo(BaseSchema):
    id: int
    title: str
    is_private: bool = Field(..., validation_alias="isPrivate")
    username: Optional[str] = None

class ChatInfoExt(ChatInfo):
    is_channel: bool = Field(..., validation_alias="isChannel")
    link: Optional[str] = None

class Paging(BaseSchema):
    total: int
    current_page: int = Field(..., validation_alias="currentPage")
    page_size: int = Field(..., validation_alias="pageSize")
    total_pages: int = Field(..., validation_alias="totalPages")

# User Models
class ResolvedUser(BaseSchema):
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_active: bool
    is_bot: bool
    has_premium: Optional[bool] = None

class UserStatsMin(BaseSchema):
    id: int
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_bot: bool = False
    is_active: bool = False
    first_msg_date: Optional[datetime] = None
    last_msg_date: Optional[datetime] = None
    total_msg_count: int
    msg_in_groups_count: int
    adm_in_groups: int
    usernames_count: int
    names_count: int
    total_groups: int

class UserStats(UserStatsMin):
    is_cyrillic_primary: Optional[bool] = None
    lang_code: Optional[str] = None
    unique_percent: Optional[float] = None
    circle_count: int
    voice_count: int
    reply_percent: float
    media_percent: float
    link_percent: float
    favorite_chat: Optional[ChatInfo] = None
    media_usage: Optional[str] = None
    # what the user put on their profile, when Funstat has it
    about: Optional[str] = None
    birth_day: Optional[int] = None
    birth_month: Optional[int] = None
    birth_year: Optional[int] = None
    personal_channel_id: Optional[int] = None
    gift_count: Optional[int] = None
    stars_level: Optional[int] = None

class UserMessage(BaseSchema):
    date: datetime
    message_id: int = Field(..., validation_alias="messageId")
    reply_to_message_id: Optional[int] = Field(None, validation_alias="replyToMessageId")
    media_code: Optional[int] = Field(None, validation_alias="mediaCode")
    media_name: Optional[str] = Field(None, validation_alias="mediaName")
    text: Optional[str] = None
    group: Optional[ChatInfo] = None

class UsrChatInfo(BaseSchema):
    chat: ChatInfo
    last_message_id: Optional[int] = Field(None, validation_alias="lastMessageId")
    messages_count: Optional[int] = Field(None, validation_alias="messagesCount")
    last_message: Optional[datetime] = Field(None, validation_alias="lastMessage")
    first_message: Optional[datetime] = Field(None, validation_alias="firstMessage")
    is_admin: bool = Field(False, validation_alias="isAdmin")
    is_left: bool = Field(False, validation_alias="isLeft")

class UserNamesHistory(BaseSchema):
    name: str
    date_time: datetime

class CombinedUserHistory(BaseSchema):
    value: str
    type: Literal["name", "username"]
    date_time: datetime


class UCommonGroupInfo(BaseSchema):
    user_id: int
    common_groups: int
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    username: Optional[str] = None
    is_user_active: bool

# Group Models
class GroupMember(BaseSchema):
    id: Optional[int] = None
    username: Optional[str] = None
    name: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: Optional[bool] = None
    is_active: bool = False
    today_msg: int = 0
    has_prem: Optional[bool] = None
    has_photo: bool = False
    dc_id: Optional[int] = None

# Sticker Models
class StickerInfo(BaseSchema):
    sticker_set_id: int
    last_seen: datetime
    min_seen: datetime
    resolved: Optional[datetime] = None
    title: Optional[str] = None
    short_name: Optional[str] = None
    stickers_count: Optional[int] = None

# Search Models
class WhoWroteText(BaseSchema):
    message_id: Optional[int] = None
    user_id: Optional[int] = None
    date: Optional[datetime] = None
    name: Optional[str] = None
    username: Optional[str] = None
    is_active: bool = False
    group: Optional[ChatInfoExt] = None
    text: Optional[str] = None

class UsernameUsageModel(BaseSchema):
    actual_users: Optional[list[ResolvedUser]] = Field(None, validation_alias="actualUsers")
    usage_by_users_in_the_past: Optional[list[ResolvedUser]] = Field(None, validation_alias="usageByUsersInThePast")
    actual_groups_or_channels: Optional[list[ChatInfoExt]] = Field(None, validation_alias="actualGroupsOrChannels")
    mention_by_channel_or_group_desc: Optional[list[ChatInfoExt]] = Field(None, validation_alias="mentionByChannelOrGroupDesc")

# Response Models
class ApiResponse(BaseSchema):
    success: bool
    tech: TechInfo
    # Fixed: 'any' is not valid, must be 'Any'
    data: Optional[Any] = None

class PagedResponse(ApiResponse):
    paging: Paging

# Media Thumbnail Model
class MediaThumbnail(BaseSchema):
    message_id: int
    chat_id: int
    thumbnail_url: str
    media_type: str
    generated_at: datetime

class MessageContext(BaseSchema):
    """Structured message context data"""
    chat_id: str
    target_message: dict[str, Any]
    previous_messages: list[dict[str, Any]]
    next_messages: list[dict[str, Any]]
    reply_chain: list[dict[str, Any]]
    context_size: int
    total_messages: int

class ThumbnailResult(BaseSchema):
    """Structured thumbnail generation result"""
    message_id: int
    chat_identifier: str
    media_type: str
    thumbnail_path: str
    thumbnail_url: str
    file_size: int
    cached: bool
    generated_at: datetime
