from pydantic import BaseModel, Field, model_validator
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

class RecommendationSource(BaseModel):
    mode: Literal["genre_focus", "mixed", "exploration", "cold_start"]
    focused_genre: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_focused_genre(self):
        if (self.mode == "genre_focus") != (self.focused_genre is not None):
            raise ValueError("A focused genre is required only for genre-focused recommendations")
        return self


class RecommendationItem(MediaItem):
    recommendation: RecommendationSource

class SharedTitle(MediaItem):
    viewer_feedback: Literal["like", "dislike"] | None

class TitleFeedback(BaseModel):
    user_id: int = Field(gt=0, le=2_147_483_647)
    media_id: int = Field(gt=0, le=2_147_483_647)
    feedback: Literal["like", "dislike"] | None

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

class DisplayAttribution(BaseModel):
    event_id: UUID
    recommendation: RecommendationSource | None = None


class FeedbackPayload(BaseModel):
    user_id: int
    media_id: int
    feedback: Literal["like", "dislike"]
    display: DisplayAttribution | None = None


class MediaDisplayIn(DisplayAttribution):
    media_id: int = Field(gt=0)


class MediaDisplayOut(BaseModel):
    id: int
    media_id: int
    event_id: UUID
    displayed_at: datetime

class AccountsLinkPayload(BaseModel):
    recipient_id: int = Field(gt=0, le=2_147_483_647)
    requester_id: int = Field(gt=0, le=2_147_483_647)


class FriendCodeInvite(BaseModel):
    requester_id: int = Field(gt=0, le=2_147_483_647)
    friend_code: str = Field(pattern=r"^[0-9A-F]{12}$")


class LinkedAccount(BaseModel):
    id: int
    name: str
    picture: str
    status: Literal["incoming", "outgoing", "linked"]


class AccountLinks(BaseModel):
    friend_code: str
    connections: list[LinkedAccount]
