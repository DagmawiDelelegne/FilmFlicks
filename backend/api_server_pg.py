import os
import secrets
from uuid import UUID, uuid4
from fastapi import FastAPI, HTTPException, Depends, Header, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import select, case, delete, desc, func, update
from sqlalchemy.dialects.postgresql import insert
from contextlib import asynccontextmanager
from recommender import get_recommendations, build_recommender_index

from dotenv import load_dotenv

from schemas import MediaItem,OAuthLoginIn,UserOut,LikePayload, PaginatedMediaResponse, FeedbackPayload, AccountOut, AccountsLinkPayload
from schemas import DisplayAttribution, LikedListShareStatus, MediaDisplayIn, MediaDisplayOut, MediaType, RecommendationItem
from schemas import AccountLinks, FriendCodeInvite, LinkedAccount
from schemas import SharedTitle, TitleFeedback
from models import Media, User, UserAuthAccount, UserMediaFeedback, LatestFeedback
from models import LikedListShare, MediaDisplay, AccountLink
from database import sessionLocal
from helpers import (
    get_preference_categories,
    get_recent_displays,
    media_to_api_item,
    normalize_preferred_genres,
)
from recommender import get_recommendations

@asynccontextmanager
async def lifespan(app: FastAPI):
    with sessionLocal() as db:
        app.state.recommender_index = build_recommender_index(db)

    yield


api = FastAPI(lifespan=lifespan)

load_dotenv()
INTERNAL_API_SECRET = os.getenv("INTERNAL_API_SECRET")
FRONTEND_URL = os.getenv("FRONTEND_URL")


api.add_middleware(
    CORSMiddleware,
    allow_origins= [FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# use interal secret to ensure that important endpoints are accessed by a trusted server side request. 
def require_internal_secret(backend_internal_secret: str | None = Header(default=None)):
    if not INTERNAL_API_SECRET:
        raise HTTPException(status_code=500, detail="Internal API secret not configured")
    if not backend_internal_secret:
        raise HTTPException(status_code=401, detail="Missing internal API secret")
    if not secrets.compare_digest(backend_internal_secret,INTERNAL_API_SECRET):
        raise HTTPException(status_code=401, detail="Invalid internal API secret")

# create a database session for the request and close it afterward.
def get_db():
    db = sessionLocal()
    try:
        yield db
    finally:
        db.close()

@api.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok"}

"""
OAuth for user sign in/up
currently only allowes an email to be linked to one provider .
"""
@api.post("/api/auth/sync-user", response_model=UserOut)
def sync_user(payload: OAuthLoginIn,
              _: bool = Depends(require_internal_secret),
              db: Session = Depends(get_db),):
    statement = (
        select(UserAuthAccount).where(
            UserAuthAccount.provider == payload.provider,
            UserAuthAccount.provider_user_id == payload.provider_user_id
        )
    )

    account = db.scalar(statement)

    if account:
        user = db.get(User,account.user_id)
        if not user:
            raise HTTPException(status_code=500, detail="Auth account points to missing user")
        return UserOut(
            id=user.id,
            email=user.email,
            email_verified=user.email_verified,
            name=user.name,
            picture=user.picture,
        )

    existing_email_user = db.scalar(
    select(User).where(User.email == payload.email)
    )

    if existing_email_user:
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists. Sign in with the original provider first.",
        )

    user = User(
        email = payload.email,
        email_verified = payload.email_verified,
        name=payload.name,
        picture=payload.picture,
    )   
    db.add(user)
    db.flush()

    auth_account = UserAuthAccount(
        user_id=user.id,
        provider=payload.provider,
        provider_user_id = payload.provider_user_id,
    )

    db.add(auth_account)
    db.commit()
    db.refresh(user)

    return UserOut(
        id=user.id,
        email=user.email,
        email_verified=user.email_verified,
        name=user.name,
        picture=user.picture,
    )

@api.get("/api/users/{user_id}", response_model=AccountOut)
def get_account(
    user_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    user = db.get(User,user_id)

    if user is None:
        raise HTTPException( status_code=404, detail = "User not found",)

    providers = db.scalars(
        select(UserAuthAccount.provider).
        where(UserAuthAccount.user_id == user_id).
        distinct().
        order_by(UserAuthAccount.provider)
    ).all()

    return AccountOut(
        id=user.id,
        email=user.email,
        email_verified=user.email_verified,
        name=user.name,
        picture=user.picture,
        created_at=user.created_at,
        providers=list(providers),
    )

@api.delete("/api/users/{user_id}", response_model=dict[str, bool])
def delete_account(
    user_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)

    if user is None:
        return {"ok": True}

    db.delete(user)
    db.commit()

    return {"ok": True}

"""
Search media by title
"""
@api.get("/api/search", response_model=PaginatedMediaResponse)
def search(query: str, page: int = Query(default=1, ge=1), limit: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db)):
    query = query.strip()

    if not query:
        raise HTTPException(status_code=400, detail="query is required")

    search_text = f"%{query}%"
    starts_with = f"{query}%"
    offset = (page - 1) * limit

    statement = (
        select(Media)
        .where(Media.title.ilike(search_text))
        .order_by(
            case(
            (Media.title.ilike(starts_with), 0),
            else_=1,
        ),
        desc(Media.popularity),
        desc(Media.vote_count),
        Media.id,
        )
        .offset(offset)
        .limit(limit + 1)
    )
    media_results = db.scalars(statement).all()
    has_next = len(media_results) > limit
    page_items = media_results[:limit]
    total = db.scalar(
        select(func.count()).select_from(Media)
        .where(Media.title.ilike(search_text))
    ) or 0

    return PaginatedMediaResponse(
        items=[media_to_api_item(media) for media in page_items],
        page=page,
        limit=limit,
        has_next=has_next,
        total_pages=(total + limit - 1) // limit,
    )


# Provide ids of medias already liked by the user for search page
@api.get("/api/likes/{user_id}/ids", response_model=list[int])
def liked_ids(user_id: int, _: bool = Depends(require_internal_secret), db: Session= Depends(get_db)):
    statement = (
        select(UserMediaFeedback.media_id).where(
            UserMediaFeedback.user_id == user_id,
            UserMediaFeedback.feedback == "like",
        )
    )
    return list(db.scalars(statement).all())

# returns a list of MediaItems liked by the user
@api.get("/api/likes/{user_id}", response_model=PaginatedMediaResponse)
def liked_media(user_id: int,
                page : int = Query(default=1, ge=1),
                limit : int = Query(default=10, ge=1, le=50),
                _: bool = Depends(require_internal_secret),
                db: Session = Depends(get_db)):
    return liked_media_page(db, user_id, page, limit)


def liked_media_page(
    db: Session, user_id: int, page: int, limit: int, *, shared: bool = False,
) -> PaginatedMediaResponse:
    offset = (page - 1) * limit
    liked_titles = (
        select(Media)
        .join(UserMediaFeedback, UserMediaFeedback.media_id == Media.id)
        .where(
            UserMediaFeedback.user_id == user_id,
            UserMediaFeedback.feedback == "like",
        )
    )
    if shared:
        liked_titles = liked_titles.where(Media.adult.is_(False))

    statement = (
        liked_titles
        .order_by(desc(UserMediaFeedback.created_at), Media.id)
        .offset(offset)
        .limit(limit+1)
    )

    media_results = db.scalars(statement).all()
    has_next = len(media_results) > limit
    page_items = media_results[:limit]
    total = db.scalar(liked_titles.with_only_columns(func.count(), maintain_column_froms=True)) or 0
    return PaginatedMediaResponse(
        items=[media_to_api_item(media) for media in page_items],
        page=page,
        limit=limit,
        has_next=has_next,
        total_pages=(total + limit - 1) // limit,
    )


@api.get("/api/shares/liked-list/users/{user_id}", response_model=LikedListShareStatus)
def liked_list_share_status(
    user_id: int,
    _=Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    share = db.get(LikedListShare, user_id)
    return LikedListShareStatus(token=share.token if share else None)


@api.post("/api/shares/liked-list/users/{user_id}", response_model=LikedListShareStatus)
def enable_liked_list_sharing(
    user_id: int,
    _=Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="Account not found")

    # Repeated enable requests keep the current link, even if they arrive together.
    statement = (
        insert(LikedListShare).values(user_id=user_id, token=uuid4())
        .on_conflict_do_update(
            index_elements=[LikedListShare.user_id],
            set_={"token": LikedListShare.token},
        )
        .returning(LikedListShare.token)
    )
    token = db.execute(statement).scalar_one()
    db.commit()
    return LikedListShareStatus(token=token)


@api.delete("/api/shares/liked-list/users/{user_id}", response_model=LikedListShareStatus)
def disable_liked_list_sharing(
    user_id: int,
    _=Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    db.execute(delete(LikedListShare).where(LikedListShare.user_id == user_id))
    db.commit()
    return LikedListShareStatus()


def require_share_viewer(
    viewer_id: int = Query(gt=0, le=2_147_483_647),
    _=Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    if db.get(User, viewer_id) is None:
        raise HTTPException(status_code=401, detail="Account not found")
    return viewer_id


@api.get("/api/shares/liked-list/{token}", response_model=PaginatedMediaResponse)
def view_liked_list_share(
    token: UUID,
    page: int = Query(default=1, ge=1, le=100_000),
    limit: int = Query(default=12, ge=1, le=50),
    _=Depends(require_share_viewer),
    db: Session = Depends(get_db),
):
    user_id = db.scalar(select(LikedListShare.user_id).where(LikedListShare.token == token))
    if user_id is None:
        raise HTTPException(status_code=404, detail="This liked list link is unavailable")
    return liked_media_page(db, user_id, page, limit, shared=True)


@api.get("/api/shares/titles/{media_type}/{tmdb_id}", response_model=SharedTitle)
def view_title_share(
    media_type: MediaType,
    tmdb_id: int = Path(gt=0, le=2_147_483_647),
    viewer_id: int = Depends(require_share_viewer),
    db: Session = Depends(get_db),
):
    media = db.scalar(select(Media).where(
        Media.media_type == media_type,
        Media.tmdb_id == tmdb_id,
        Media.adult.is_(False),
    ))
    if media is None:
        raise HTTPException(status_code=404, detail="Title not found")
    feedback = db.get(UserMediaFeedback, (viewer_id, media.id))
    return SharedTitle(
        **media_to_api_item(media).model_dump(),
        viewer_feedback=feedback.feedback if feedback else None,
    )

# updates or addes to the user's feedback table
@api.post("/api/likes")
def like_media(
    payload: LikePayload,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    user = db.get(User, payload.user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )
    
    feedback = db.get(UserMediaFeedback, (payload.user_id, payload.media_id))

    if feedback:
        feedback.feedback = "like"
    else:
        feedback = UserMediaFeedback(
            user_id=payload.user_id,
            media_id=payload.media_id,
            feedback="like",
        )
        db.add(feedback)

    db.commit()
    return {"ok": True}

@api.get("/api/likes/{user_id}/count")
def liked_count(
    user_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    count = db.scalar(
        select(func.count())
        .select_from(UserMediaFeedback)
        .where(
            UserMediaFeedback.user_id == user_id,
            UserMediaFeedback.feedback == "like",
        )
    )
    return {"count": count or 0}


@api.get("/api/rec/{user_id}", response_model=list[RecommendationItem])
def recommended_media(
    user_id: int,
    request: Request,
    limit: int = Query(default=3, ge=1, le=3),
    exclude_ids: list[int] | None = Query(default=None),
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    recommendations = get_recommendations(
        user_id=user_id,
        db=db,index=request.app.state.recommender_index,
        limit=limit,
        exclude_ids=exclude_ids
        )
    return [
        RecommendationItem(**media_to_api_item(media).model_dump(), recommendation=source)
        for media, source in recommendations
    ]


def get_or_create_display(
    user_id: int,
    media_id: int,
    attribution: DisplayAttribution,
    db: Session,
) -> int:
    source = attribution.recommendation
    statement = (
        insert(MediaDisplay)
        .values(
            user_id=user_id,
            media_id=media_id,
            event_id=attribution.event_id,
            selection_mode=source.mode if source else None,
            focused_genre=source.focused_genre if source else None,
        )
        .on_conflict_do_nothing(
            constraint="uq_media_displays_user_event",
        )
        .returning(MediaDisplay.id)
    )

    display_id = db.scalar(statement)

    if display_id is not None:
        return display_id

    existing = db.execute(
        select(MediaDisplay.id, MediaDisplay.media_id).where(
            MediaDisplay.user_id == user_id,
            MediaDisplay.event_id == attribution.event_id,
        )
    ).one()
    if existing.media_id != media_id:
        raise HTTPException(
            status_code=409,
            detail="Event ID already belongs to another media item",
        )
    return existing.id


@api.post("/api/displays/{user_id}", response_model=dict[str, bool])
def record_display(
    user_id: int,
    payload: MediaDisplayIn,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="User not found")

    if db.get(Media, payload.media_id) is None:
        raise HTTPException(status_code=404, detail="Media not found")

    get_or_create_display(user_id, payload.media_id, payload, db)
    db.commit()
    return {"ok": True}


@api.get("/api/displays/{user_id}", response_model=list[MediaDisplayOut])
def recent_displays(
    user_id: int,
    limit: int = Query(default=20, ge=1, le=100),
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    if db.get(User, user_id) is None:
        raise HTTPException(status_code=404, detail="User not found")

    displays = get_recent_displays(user_id=user_id, db=db, limit=limit)
    return [
        MediaDisplayOut(
            id=display.id,
            media_id=display.media_id,
            event_id=display.event_id,
            displayed_at=display.displayed_at,
        )
        for display in displays
    ]

@api.put("/api/feedback")
def set_title_feedback(
    payload: TitleFeedback,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    """Set or clear the viewer's choice without recording a Discovery swipe."""
    if db.get(User, payload.user_id, with_for_update={"key_share": True}) is None:
        raise HTTPException(status_code=404, detail="User not found")
    media = db.get(Media, payload.media_id)
    if media is None or media.adult is not False:
        raise HTTPException(status_code=404, detail="Title not found")

    current = db.get(UserMediaFeedback, (payload.user_id, payload.media_id))
    if (current.feedback if current else None) == payload.feedback:
        return {"ok": True}

    if payload.feedback is None:
        db.delete(current)
    elif current is None:
        db.add(UserMediaFeedback(
            user_id=payload.user_id, media_id=payload.media_id, feedback=payload.feedback,
        ))
    else:
        current.feedback = payload.feedback
        current.created_at = func.now()

    # A previous swipe on this same title must never undo a newer explicit choice.
    db.execute(delete(LatestFeedback).where(
        LatestFeedback.user_id == payload.user_id,
        LatestFeedback.media_id == payload.media_id,
    ))
    db.commit()
    return {"ok": True}


@api.post("/api/feedback")
def save_feedback(
    payload: FeedbackPayload,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    # Serialize swipes and Undo while allowing display inserts to reference the user.
    user = db.get(User, payload.user_id, with_for_update={"key_share": True})

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )
    
    media = db.get(Media, payload.media_id)

    if not media:
        raise HTTPException(status_code=404, detail="Media not found")

    display_id = None
    if payload.display is not None:
        display_id = get_or_create_display(payload.user_id, payload.media_id, payload.display, db)
        db.execute(
            update(MediaDisplay).where(MediaDisplay.id == display_id).values(feedback=payload.feedback)
        )

    feedback = db.get(UserMediaFeedback, (payload.user_id, payload.media_id))

    if feedback:
        feedback.feedback = payload.feedback
    else:
        feedback = UserMediaFeedback(
            user_id=payload.user_id,
            media_id=payload.media_id,
            feedback=payload.feedback,
        )
        db.add(feedback)

    latest_feedback = db.get(LatestFeedback, payload.user_id)

    if latest_feedback:
        latest_feedback.media_id = payload.media_id
        latest_feedback.feedback = payload.feedback
        latest_feedback.updated_at = func.now()
        latest_feedback.display_id = display_id
    else:
        latest_feedback = LatestFeedback(
            user_id=payload.user_id,
            media_id=payload.media_id,
            feedback=payload.feedback,
            display_id=display_id,
        )
        db.add(latest_feedback)

    db.commit()
    return {"ok": True}


@api.post("/api/undo/{user_id}")
def undo_latest_feedback(
    user_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    db.get(User, user_id, with_for_update={"key_share": True})
    latest_feedback = db.get(LatestFeedback, user_id)

    if not latest_feedback:
        raise HTTPException(status_code=400, detail="No feedback to undo")

    feedback = db.get(UserMediaFeedback, (user_id, latest_feedback.media_id))

    if feedback and feedback.feedback == latest_feedback.feedback:
        db.delete(feedback)

    if latest_feedback.display_id is not None:
        db.execute(
            update(MediaDisplay)
            .where(MediaDisplay.id == latest_feedback.display_id, MediaDisplay.user_id == user_id)
            .values(feedback=None)
        )

    db.delete(latest_feedback)
    db.commit()

    return {"ok": True}


@api.delete("/api/likes/{user_id}/{media_id}")
def unlike_media(
    user_id: int,
    media_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    feedback = db.get(UserMediaFeedback, (user_id, media_id))

    if feedback and feedback.feedback == "like":
        db.delete(feedback)
        db.commit()

    return {"ok": True}


@api.post("/api/onboarding/{user_id}")
def user_onboarding(
    user_id: int,
    genre_list : list[str],
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):

    user = db.get(User, (user_id))

    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    user.preferred_genres = normalize_preferred_genres(genre_list)
    user.genre_onboarding_completed = True

    db.commit()
    return {"ok": True}

@api.get("/api/onboarding/{user_id}")
def get_onboarding(
    user_id: int,
    _ : bool = Depends(require_internal_secret),
    db : Session = Depends(get_db),
):

    user = db.get(User, (user_id))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    return {
        "preferred_genres": normalize_preferred_genres(user.preferred_genres),
        "onboarding_completed": user.genre_onboarding_completed,
    }

@api.get("/api/stats/genres/{user_id}", response_model = dict[str,int])
def get_stats(user_id: int,
              _ : bool = Depends(require_internal_secret),
              db : Session = Depends(get_db)):
    statement = (
        select(Media.genres, Media.is_anime).join(
            UserMediaFeedback,
            UserMediaFeedback.media_id == Media.id,
        ).where(
            UserMediaFeedback.user_id == user_id,
            UserMediaFeedback.feedback == "like",
        )
    )

    media_rows = db.execute(statement).all()

    genre_dict = {}
    for media in media_rows:
        for genre in get_preference_categories(media.genres, media.is_anime):
            if genre not in genre_dict:
                genre_dict[genre] = 1
            else:
                genre_dict[genre] += 1

    return genre_dict

@api.get("/api/stats/streaming/{user_id}", response_model = dict[str, int])
def get_streaming(user_id: int, 
                  _ : bool = Depends(require_internal_secret),
                  db : Session = Depends(get_db)):

    statement = (
        select(Media.primary_streaming_service)
        .join(
            UserMediaFeedback,
            UserMediaFeedback.media_id == Media.id
        ).where(
            UserMediaFeedback.user_id == user_id,
            UserMediaFeedback.feedback == "like"
        )
    )
    streaming = db.scalars(statement).all()
    
    streaming_counts = {}

    for service in streaming:
        service = (service or "").strip()

        if not service:
            continue

        if service not in streaming_counts:
            streaming_counts[service] = 1
        else:
            streaming_counts[service] += 1

    return streaming_counts

@api.get("/api/stats/{user_id}", response_model = dict[str,int])
def feedback_stat(user_id : int,
                  _ : bool = Depends(require_internal_secret),
                  db : Session = Depends(get_db)):
    statement = (
        select(UserMediaFeedback.feedback)
        .where(UserMediaFeedback.user_id == user_id)
    )

    feedbacks = db.scalars(statement)
    counts = {
        "liked" : 0,
        "disliked" : 0,
    }
    
    for feedback in feedbacks:
        if feedback == "like":
            counts["liked"] += 1
        elif feedback == "dislike":
            counts["disliked"] += 1

    return counts


@api.get("/api/accounts-links/{user_id}", response_model=AccountLinks)
def account_links(
    user_id: int,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found")

    other_id = case(
        (AccountLink.user_a_id == user_id, AccountLink.user_b_id),
        else_=AccountLink.user_a_id,
    )
    statement = (
        select(User.id, User.name, User.picture, AccountLink.linked_status, AccountLink.requested_by)
        .select_from(AccountLink)
        .join(User, User.id == other_id)
        .where((AccountLink.user_a_id == user_id) | (AccountLink.user_b_id == user_id))
        .order_by(func.lower(User.name), User.id)
    )
    connections = []
    for row in db.execute(statement):
        status = "linked"
        if not row.linked_status:
            status = "outgoing" if row.requested_by == user_id else "incoming"
        connections.append(LinkedAccount(
            id=row.id, name=row.name or "FilmFlicks member", picture=row.picture, status=status,
        ))
    return AccountLinks(friend_code=user.friend_code, connections=connections)


@api.post("/api/accounts-links")
def accounts_link(
    payload: FriendCodeInvite | AccountsLinkPayload,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    requester_id = payload.requester_id
    if isinstance(payload, FriendCodeInvite):
        recipient_id = db.scalar(select(User.id).where(User.friend_code == payload.friend_code))
        if recipient_id is None:
            raise HTTPException(status_code=404, detail="No account found for that friend code.")
    else:
        recipient_id = payload.recipient_id

    if requester_id == recipient_id:
        raise HTTPException(status_code=400, detail="Enter your friend's code instead of your own.")
    pair = tuple(sorted((requester_id, recipient_id)))
    # Lock the two accounts in a consistent order while creating the relationship.
    users = db.scalars(
        select(User.id).where(User.id.in_(pair)).order_by(User.id)
        .with_for_update(read=True, key_share=True)
    ).all()
    if len(users) != 2:
        raise HTTPException(status_code=404, detail="Account not found")

    # Simultaneous requests in either direction must preserve the original sender.
    created = db.scalar(
        insert(AccountLink)
        .values(user_a_id=pair[0], user_b_id=pair[1], requested_by=requester_id)
        .on_conflict_do_nothing(index_elements=[AccountLink.user_a_id, AccountLink.user_b_id])
        .returning(AccountLink.requested_by)
    )
    if created is None:
        existing = db.get(AccountLink, pair)
        if existing is None:
            raise HTTPException(status_code=409, detail="Request changed. Please try again.")
        if isinstance(payload, FriendCodeInvite):
            if existing.linked_status:
                raise HTTPException(status_code=409, detail="You are already linked.")
            if existing.requested_by != requester_id:
                raise HTTPException(status_code=409, detail="This friend already sent you a request.")
        return {"linked_status": existing.linked_status}

    db.commit()
    return {"linked_status": False}


@api.patch("/api/accounts-links")
def link_accept(
    payload: AccountsLinkPayload,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    pair = tuple(sorted((payload.requester_id, payload.recipient_id)))
    link = db.get(AccountLink, pair, with_for_update=True)
    if link is None:
        raise HTTPException(status_code=404, detail="This request is no longer available.")
    if payload.recipient_id == link.requested_by:
        raise HTTPException(status_code=403, detail="Only the recipient can accept.")
    link.linked_status = True
    db.commit()
    return {"linked_status": True}


@api.delete("/api/accounts-unlink")
def accounts_unlink(
    payload: AccountsLinkPayload,
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    pair = tuple(sorted((payload.requester_id, payload.recipient_id)))
    link = db.get(AccountLink, pair, with_for_update=True)
    if link is None:
        raise HTTPException(status_code=404, detail="This connection is no longer available.")
    db.delete(link)
    db.commit()
    return {"ok": True}


@api.get("/api/mutual-likes", response_model=PaginatedMediaResponse | list[MediaItem])
def mutual_likes(
    requester_id: int = Query(gt=0, le=2_147_483_647),
    recipient_id: int = Query(gt=0, le=2_147_483_647),
    page: int | None = Query(default=None, ge=1, le=100_000),
    limit: int = Query(default=12, ge=1, le=50),
    _: bool = Depends(require_internal_secret),
    db: Session = Depends(get_db),
):
    pair = tuple(sorted((requester_id, recipient_id)))
    link = db.get(AccountLink, pair, with_for_update={"read": True})
    if link is None or not link.linked_status:
        raise HTTPException(
            status_code=403,
            detail="An accepted account link is required to view mutual likes.",
        )

    mutual = (
        select(
            UserMediaFeedback.media_id,
            func.max(UserMediaFeedback.created_at).label("matched_at"),
        )
        .where(
            UserMediaFeedback.user_id.in_(pair),
            UserMediaFeedback.feedback == "like",
        )
        .group_by(UserMediaFeedback.media_id)
        .having(func.count() == 2)
        .subquery()
    )
    titles = (
        select(Media)
        .join(mutual, mutual.c.media_id == Media.id)
        .where(Media.adult.is_(False))
    )
    ordered = titles.order_by(mutual.c.matched_at.desc(), Media.id)
    if page is None:
        return [media_to_api_item(media) for media in db.scalars(ordered)]

    total = db.scalar(titles.with_only_columns(func.count(), maintain_column_froms=True)) or 0
    items = db.scalars(ordered.offset((page - 1) * limit).limit(limit))
    return PaginatedMediaResponse(
        items=[media_to_api_item(media) for media in items],
        page=page,
        limit=limit,
        has_next=page * limit < total,
        total_pages=(total + limit - 1) // limit,
    )
