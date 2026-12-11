from pydantic import BaseModel, Field
from typing import List, Literal
from datetime import datetime
from uuid import UUID
MediaType = Literal["movie","tv"]
OAuthProvider = Literal["google","github","instagram"]

class MediaItem(BaseModel):
    id: int
    tmdb_id: int
    title: str
    overview: str = ""
    genres: List[str] = []
    thumbnail_url: str = ""
    media_type: MediaType
    release_date: str = ""     
    vote_average: float = 0.0  
    streaming_service: str = ""  
    is_anime: bool = False 

class PaginatedMediaResponse(BaseModel):
    items: list[MediaItem]
    page: int
    limit: int
    has_next: bool
    total_pages: int


class LikedListShareStatus(BaseModel):
    token: UUID | None = None

class OAuthLoginIn(BaseModel):
    provider: OAuthProvider
    provider_user_id: str
    email: str
    email_verified: bool = False
    name: str
    picture: str = ""

class UserOut(BaseModel):
    id: int
    email: str
    email_verified: bool
    name: str
    picture: str

class AccountOut(UserOut):
    created_at: datetime
    providers: list[str]
    
class LikePayload(BaseModel):
    user_id: int
    media_id: int

class FeedbackPayload(BaseModel):
    user_id: int
    media_id: int
    feedback: Literal["like", "dislike"]


class MediaDisplayIn(BaseModel):
    media_id: int = Field(gt=0)
    event_id: UUID


class MediaDisplayOut(BaseModel):
    id: int
    media_id: int
    event_id: UUID
    displayed_at: datetime

class AccountsLinkPayload(BaseModel):
    recipient_id: int
    requester_id: int
