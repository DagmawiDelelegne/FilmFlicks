from datetime import date
import random
import re
from typing import NamedTuple

import numpy as np
from fastapi import HTTPException
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import MultiLabelBinarizer, normalize
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from helpers import get_preference_categories, normalize_preferred_genres
from models import Media, MediaDisplay, User, UserMediaFeedback
from schemas import RecommendationSource


GENRE_FOCUS_SHARE = 0.50
EXPLORATION_SHARE = 0.20
ONBOARDING_PRIOR_STRENGTH = 25
GENRE_FEEDBACK_PRIOR = 10
MIN_GENRE_SELECTION_WEIGHT = 0.10
GENRE_RATING_BOOST = 0.15

ATTRIBUTE_PRIOR = 6
RELEASE_PERIOD_WEIGHT = 2.5
RELEASE_PERIOD_PRIOR = 5.0

DIVERSITY_WEIGHTS = {
    "genre_matrix": 0.25,
    "context_matrix": 0.10,
    "keyword_matrix": 0.30,
    "overview_matrix": 0.25,
    "title_matrix": 0.10,
}

NEIGHBOR_WEIGHTS = {
    "keyword_matrix": 0.65,
    "overview_matrix": 0.40,
    "title_matrix": 0.65,
}

GENRE_ALIASES = {
    "Action & Adventure": ["Action", "Adventure"],
    "Sci-Fi & Fantasy": ["Science Fiction", "Fantasy"],
    "War & Politics": ["War", "Politics"],
}


def normalize_genres(genres: list[str]) -> list[str]:
    normalized = set()

    for genre in genres:
        genre = genre.strip()
        if genre:
            normalized.update(GENRE_ALIASES.get(genre, [genre]))

    return sorted(normalized)


def normalize_keywords(keywords: list[str]) -> list[str]:
    return sorted({
        keyword.strip().casefold()
        for keyword in keywords
        if keyword.strip()
    })


def standardize_by_format(values, formats):
    """Movies and TV have different rating distributions and audience sizes."""
    scores = np.zeros(len(values), dtype=np.float32)
    for kind in np.unique(formats):
        mask = formats == kind
        sample = values[mask]
        if len(sample) < 2 or sample.max() == sample.min():
            continue
        scores[mask] = (sample - sample.mean()) / sample.std()
    return np.clip(scores, -2.0, 2.3)


def text_features(texts, **options):
    vectorizer = TfidfVectorizer(stop_words="english", dtype=np.float32, **options)
    analyzer = vectorizer.build_analyzer()
    if not any(analyzer(text) for text in texts):
        return csr_matrix((len(texts), 0), dtype=np.float32)
    return vectorizer.fit_transform(texts)


def title_group(title: str) -> str:
    """Approximate a series for short-term spacing when no collection ID exists."""
    base = re.split(r":|\s[-–—]\s", title.casefold(), maxsplit=1)[0].strip()
    base = re.sub(r"\s+(?:part\s+)?(?:\d+|ii|iii|iv|v|vi|vii|viii|ix|x)$", "", base)
    return base.removeprefix("the ")


def build_release_period_matrix(release_dates: list[date | None]):
    """Represent release years using overlapping decade anchors."""
    today = date.today()
    years = np.array([
        value.year if value is not None and value <= today else 0
        for value in release_dates
    ], dtype=np.int32)
    valid = years > 0

    if not np.any(valid):
        return (
            np.zeros((len(years), 0), dtype=np.float32),
            np.array([], dtype=np.int32),
        )

    first_period = int(years[valid].min() // 10 * 10)
    last_period = int(years[valid].max() // 10 * 10 + 10)
    periods = np.arange(first_period, last_period + 1, 10)
    matrix = np.zeros((len(years), len(periods)), dtype=np.float32)

    for row in np.flatnonzero(valid):
        year = int(years[row])
        lower = (year - first_period) // 10
        upper_weight = (year % 10) / 10
        matrix[row, lower] = 1 - upper_weight
        matrix[row, lower + 1] = upper_weight

    return matrix, periods


def build_recommender_index(db: Session):
    rows = db.execute(
        select(
            Media.id,
            Media.title,
            Media.media_type,
            Media.original_language,
            Media.popularity,
            Media.genres,
            Media.keywords,
            Media.overview,
            Media.is_anime,
            Media.vote_average,
            Media.vote_count,
            Media.release_date,
        )
        .where(Media.adult.is_(False))
        .order_by(Media.id)
    ).all()

    if not rows:
        raise RuntimeError(
            "Cannot build recommendations: catalog is empty"
        )

    media_ids = [row.id for row in rows]
    raw_genre_lists = [
        normalize_genres(row.genres or [])
        for row in rows
    ]
    genre_lists = [
        get_preference_categories(genres, row.is_anime)
        for row, genres in zip(rows, raw_genre_lists)
    ]

    genre_encoder = MultiLabelBinarizer(sparse_output=True)
    genre_matrix = genre_encoder.fit_transform(genre_lists)

    keyword_lists = [
        normalize_keywords(row.keywords or [])
        for row in rows
    ]

    keyword_matrix = csr_matrix(
        (len(rows), 0),
        dtype=np.float32,
    )

    if any(keyword_lists):
        keyword_vectorizer = TfidfVectorizer(
            analyzer=normalize_keywords,
            binary=True,
            dtype=np.float32,
        )
        keyword_matrix = keyword_vectorizer.fit_transform(
            keyword_lists
        )

    overview_matrix = text_features(
        [row.overview or "" for row in rows],
        ngram_range=(1, 2),
        max_features=10000,
    )
    title_matrix = text_features(
        [row.title or "" for row in rows],
        ngram_range=(1, 2),
        token_pattern=r"(?u)\b[^\W\d_]{2,}\b",
    )
    formats = np.array([row.media_type for row in rows])
    attributes = []
    for row in rows:
        labels = [f"format:{row.media_type}"]
        if row.original_language:
            labels.append(f"language:{row.original_language}")
        attributes.append(labels)

    # Preserve the existing context signals from the original TMDB genres.
    # Derived preference labels should not become pairs such as anime:Anime.
    context_lists = [
        [
            f"{'anime' if row.is_anime else 'other'}:{genre}"
            for genre in genres
        ]
        for row, genres in zip(rows, raw_genre_lists)
    ]

    context_encoder = MultiLabelBinarizer(sparse_output=True)
    context_matrix = context_encoder.fit_transform(context_lists)

    index = {
        "media_ids": media_ids,
        "row_by_id": {
            media_id: row
            for row, media_id in enumerate(media_ids)
        },
        "genre_encoder": genre_encoder,
        "genre_matrix": genre_matrix,
        "keyword_matrix": keyword_matrix,
        "overview_matrix": overview_matrix,
        "title_matrix": title_matrix,
        "title_groups": [title_group(row.title or "") for row in rows],
        "attribute_matrix": MultiLabelBinarizer(sparse_output=True).fit_transform(attributes),
        "context_encoder": context_encoder,
        "context_matrix": context_matrix,
    }

    release_matrix, release_periods = build_release_period_matrix(
        [row.release_date for row in rows]
    )
    index["release_period_matrix"] = release_matrix
    index["release_periods"] = release_periods

    ratings = np.clip(
        np.array([row.vote_average or 0 for row in rows], dtype=np.float32),
        0,
        10,
    )
    votes = np.maximum(
        np.array([row.vote_count or 0 for row in rows], dtype=np.float32),
        0,
    )

    catalog_mean = float(ratings[votes > 0].mean()) if np.any(votes > 0) else 5.0
    confidence = votes / (votes + 100.0)

    quality = confidence * ratings + (1 - confidence) * catalog_mean
    popularity = np.maximum([row.popularity or 0 for row in rows], 0)
    index["quality_scores"] = standardize_by_format(quality, formats)
    # Compress large vote counts and cap outliers so personal taste can win.
    index["catalog_scores"] = (
        0.50 * standardize_by_format(np.log1p(votes), formats)
        + 0.32 * index["quality_scores"]
        + 0.13 * standardize_by_format(np.log1p(popularity), formats)
    )

    # Normalize each feature group before measuring title similarity.
    feature_blocks = [
        normalize(index[key].astype(np.float32)) * np.sqrt(weight)
        for key, weight in DIVERSITY_WEIGHTS.items()
        if index[key].shape[1] > 0
    ]

    if feature_blocks:
        index["diversity_matrix"] = normalize(
            hstack(feature_blocks, format="csr")
        )
    else:
        index["diversity_matrix"] = csr_matrix(
            (len(rows), 0),
            dtype=np.float32,
        )

    return index


def get_preferred_genre_vector(preferred_genres: list[str] | None, index: dict):
    if not preferred_genres:
        return None

    encoder = index["genre_encoder"]
    known_genres = set(encoder.classes_)

    selected = [
        genre
        for genre in normalize_genres(normalize_preferred_genres(preferred_genres))
        if genre in known_genres
    ]

    if not selected:
        return None

    vector = encoder.transform([selected])
    vector.sort_indices()
    return vector


def get_genre_scores(preferred_genres: list[str], index: dict):
    user_vector = get_preferred_genre_vector(preferred_genres, index)
    if user_vector is None:
        return None

    return cosine_similarity(
        user_vector,
        index["genre_matrix"],
    ).ravel()


def closest_similarity(matrix, rows):
    """Maximum cosine similarity per title for a matrix of unit-length rows."""
    closest = np.zeros(matrix.shape[0], dtype=np.float32)
    # Process the history in blocks so a large account never allocates a dense
    # catalog-by-history matrix. Each nonempty CSR row is one contiguous slice.
    for start in range(0, len(rows), 256):
        similarity = matrix @ matrix[rows[start:start + 256]].T
        offsets = similarity.indptr
        nonempty = offsets[1:] > offsets[:-1]
        maxima = np.maximum.reduceat(similarity.data, offsets[:-1][nonempty])
        closest[nonempty] = np.maximum(closest[nonempty], maxima)
    return closest


def get_content_scores(media_ids: set[int], index: dict, weights=None):
    """Find the closest examples in each feature group, preserving niche interests."""
    rows = [
        index["row_by_id"][media_id]
        for media_id in media_ids
        if media_id in index["row_by_id"]
    ]
    scores = np.zeros(len(index["media_ids"]), dtype=np.float32)
    if not rows:
        return scores

    for key, weight in (weights or NEIGHBOR_WEIGHTS).items():
        matrix = index[key]
        if matrix.shape[1] == 0:
            continue

        if key == "genre_matrix":
            matrix = normalize(matrix)
        scores += weight * closest_similarity(matrix, rows)

    return scores


def attribute_preferences(matrix, liked_rows, disliked_rows):
    """Estimate each attribute's log odds of a like relative to this user's baseline."""
    # A small prior keeps the baseline usable even during a streak of dislikes.
    baseline = (len(liked_rows) + 2) / (len(liked_rows) + len(disliked_rows) + 6)
    likes = np.asarray(matrix[liked_rows].sum(axis=0)).ravel()
    dislikes = np.asarray(matrix[disliked_rows].sum(axis=0)).ravel()
    return (
        np.log1p(likes / (ATTRIBUTE_PRIOR * baseline))
        - np.log1p(dislikes / (ATTRIBUTE_PRIOR * (1 - baseline)))
    )


def score_candidates(preferred_genres, liked_ids, disliked_ids, index):
    """Return the relevant candidate pool and each title's ranking score."""
    row_by_id = index["row_by_id"]
    liked_rows = [row_by_id[i] for i in liked_ids if i in row_by_id]
    disliked_rows = [row_by_id[i] for i in disliked_ids if i in row_by_id]
    onboarding = get_genre_scores(preferred_genres, index)
    genres = index["genre_matrix"]
    scores = index["catalog_scores"].copy()
    if onboarding is not None:
        # A match on one chosen genre is enough. Diminish the advantage of
        # accumulating many tags, especially after the user starts swiping.
        decisions = len(liked_rows) + len(disliked_rows)
        strength = max(
            0.15,
            ONBOARDING_PRIOR_STRENGTH / (decisions + ONBOARDING_PRIOR_STRENGTH),
        )
        scores += strength * np.where(onboarding > 0, 0.5 + 0.5 * onboarding, 0)

    related = get_content_scores(liked_ids, index)
    if onboarding is None and not liked_rows:
        eligible = np.ones(len(scores), dtype=bool)
    else:
        eligible = related >= 0.15
        if onboarding is not None:
            eligible |= onboarding > 0
        if liked_rows:
            liked_genres = np.asarray(genres[liked_rows].sum(axis=0)).ravel() > 0
            eligible |= (genres @ liked_genres) > 0

    if liked_rows or disliked_rows:
        # Learn from every response, including a disliked Anime title selected
        # for Comedy. Only the focus lottery uses mode-specific feedback.
        genre_preferences = attribute_preferences(genres, liked_rows, disliked_rows)
        genre_count = np.maximum(genres.getnnz(axis=1), 1)
        scores += 0.65 * (genres @ genre_preferences) / np.sqrt(genre_count)
        attributes = index["attribute_matrix"]
        scores += 0.5 * (attributes @ attribute_preferences(attributes, liked_rows, disliked_rows))
        scores += related - get_content_scores(disliked_ids, index)
        scores += RELEASE_PERIOD_WEIGHT * get_release_period_scores(liked_ids, disliked_ids, index)

    return eligible, scores


def get_release_period_scores(
    liked_ids: set[int],
    disliked_ids: set[int],
    index: dict,
):
    """Compare each period's acceptance rate with the user's overall rate."""
    matrix = index["release_period_matrix"]
    scores = np.zeros(len(index["media_ids"]), dtype=np.float32)

    if matrix.shape[1] == 0:
        return scores

    row_by_id = index["row_by_id"]
    has_date = matrix.sum(axis=1) > 0
    liked_rows = [
        row_by_id[media_id]
        for media_id in liked_ids
        if media_id in row_by_id and has_date[row_by_id[media_id]]
    ]
    disliked_rows = [
        row_by_id[media_id]
        for media_id in disliked_ids
        if media_id in row_by_id and has_date[row_by_id[media_id]]
    ]

    if not liked_rows or not disliked_rows:
        return scores

    likes_by_period = matrix[liked_rows].sum(axis=0)
    dislikes_by_period = matrix[disliked_rows].sum(axis=0)
    decisions_by_period = likes_by_period + dislikes_by_period
    overall_like_rate = len(liked_rows) / (len(liked_rows) + len(disliked_rows))

    # Sparse periods shrink toward the user's baseline; unrated periods stay
    # neutral. More exposure alone does not establish a stronger preference.
    period_preferences = (
        likes_by_period - overall_like_rate * decisions_by_period
    ) / (decisions_by_period + RELEASE_PERIOD_PRIOR)

    return np.asarray(matrix @ period_preferences, dtype=np.float32)


class RecommendationPick(NamedTuple):
    row: int
    source: RecommendationSource


def get_focused_genre_like_rates(user_id: int, db: Session) -> dict[str, float]:
    decisions = db.execute(
        select(
            MediaDisplay.focused_genre,
            func.count().filter(MediaDisplay.feedback == "like"),
            func.count(),
        )
        .where(
            MediaDisplay.user_id == user_id,
            MediaDisplay.selection_mode == "genre_focus",
            MediaDisplay.focused_genre.is_not(None),
            MediaDisplay.feedback.in_(("like", "dislike")),
        )
        .group_by(MediaDisplay.focused_genre)
    )
    return {
        genre: (likes + GENRE_FEEDBACK_PRIOR * 0.5) / (total + GENRE_FEEDBACK_PRIOR)
        for genre, likes, total in decisions
    }


def select_recommendation_rows(
    eligible,
    final_scores,
    index,
    excluded_ids,
    queued_ids,
    liked_ids,
    limit,
    rng=None,
    exploration_share=EXPLORATION_SHARE,
    preferred_genres: list[str] | None = None,
    genre_like_rates: dict[str, float] | None = None,
    recent_ids=(),
) -> list[RecommendationPick]:
    rng = random if rng is None else rng

    remaining = [
        row
        for row, media_id in enumerate(index["media_ids"])
        if media_id not in excluded_ids and eligible[row]
    ]

    if not remaining or limit <= 0:
        return []

    queued_rows = [
        index["row_by_id"][media_id]
        for media_id in queued_ids
        if media_id in index["row_by_id"]
    ]
    liked_rows = [
        index["row_by_id"][media_id]
        for media_id in liked_ids
        if media_id in index["row_by_id"]
    ]
    recent_rows = [
        index["row_by_id"][media_id]
        for media_id in recent_ids
        if media_id in index["row_by_id"]
    ]

    selected = []
    matrix = index["diversity_matrix"]
    preferred_vector = get_preferred_genre_vector(preferred_genres, index)
    cold_start = preferred_vector is None and not liked_rows
    genre_names = []
    like_rates = []
    if preferred_vector is not None:
        genre_names = index["genre_encoder"].classes_[preferred_vector.indices].tolist()
        like_rates = [(genre_like_rates or {}).get(genre, 0.5) for genre in genre_names]

    for _ in range(min(limit, len(remaining))):
        draw = rng.random()
        exploring = not cold_start and draw < exploration_share
        mode = "exploration" if exploring else "mixed"
        if cold_start:
            mode = "cold_start"
        focused_genre = None
        rating_boost = 0.0
        candidates = remaining
        if (
            preferred_vector is not None
            and exploration_share <= draw < exploration_share + GENRE_FOCUS_SHARE
        ):
            matches = (
                index["genre_matrix"][remaining][:, preferred_vector.indices].tocsc()
            )
            available_genres = np.flatnonzero(matches.getnnz(axis=0)).tolist()
            if available_genres:
                genre_column = rng.choices(
                    available_genres,
                    weights=[
                        MIN_GENRE_SELECTION_WEIGHT + like_rates[column]
                        for column in available_genres
                    ],
                    k=1,
                )[0]
                mode = "genre_focus"
                focused_genre = genre_names[genre_column]
                rating_boost = GENRE_RATING_BOOST * (
                    max(like_rates) - like_rates[genre_column]
                )
                positions = matches.getcol(genre_column).indices
                candidates = [remaining[position] for position in positions]

        relevance = final_scores[candidates]
        if rating_boost:
            relevance += rating_boost * index["quality_scores"][candidates]

        # Diversify strong matches. Comparing every title to every past like
        # both wastes memory and can push exploration toward weak matches.
        shortlist = np.argsort(-relevance, kind="stable")[:64]
        references = queued_rows + [pick.row for pick in selected]
        groups = index["title_groups"]
        recent_groups = {groups[row] for row in recent_rows + references if groups[row]}
        if recent_groups:
            # Defer sequels while there are alternatives in this genre.
            fresh = [p for p in shortlist if groups[candidates[p]] not in recent_groups]
            if fresh:
                shortlist = fresh
        candidates = [candidates[position] for position in shortlist]
        selection_scores = relevance[shortlist]
        if exploring:
            references = references + liked_rows

        if references and matrix.shape[1] > 0:
            redundancy = (matrix[candidates] @ matrix[references].T).max(axis=1)
            selection_scores -= (1.0 if exploring else 0.65) * redundancy.toarray().ravel()
        if recent_rows:
            similarity = matrix[candidates] @ matrix[recent_rows].T
            selection_scores -= np.asarray(similarity.mean(axis=1)).ravel()

        order = np.argsort(
            -selection_scores,
            kind="stable",
        )

        if exploring or cold_start:
            position = int(rng.choice(order[:10].tolist()))
        else:
            position = int(order[0])

        row = candidates[position]
        selected.append(RecommendationPick(
            row,
            RecommendationSource(mode=mode, focused_genre=focused_genre),
        ))
        remaining.remove(row)

    return selected


def get_recommendations(
    user_id: int,
    db: Session,
    index: dict,
    limit: int = 3,
    exclude_ids: list[int] | None = None,
) -> list[tuple[Media, RecommendationSource]]:
    user = db.get(User, user_id)

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    if limit <= 0:
        return []

    feedback_rows = db.execute(
        select(
            UserMediaFeedback.media_id,
            UserMediaFeedback.feedback,
        ).where(UserMediaFeedback.user_id == user_id)
    ).all()

    seen_ids = {row.media_id for row in feedback_rows}

    liked_ids = {
        row.media_id
        for row in feedback_rows
        if row.feedback == "like"
    }
    disliked_ids = {
        row.media_id
        for row in feedback_rows
        if row.feedback == "dislike"
    }

    queued_ids = set(exclude_ids or [])
    excluded_ids = seen_ids | queued_ids

    statement = select(Media).where(
        Media.adult.is_(False),
        Media.id.notin_(excluded_ids),
    )

    eligible, scores = score_candidates(
        user.preferred_genres, liked_ids, disliked_ids, index,
    )
    recent_ids = db.execute(
        select(MediaDisplay.media_id)
        .where(MediaDisplay.user_id == user_id)
        .order_by(MediaDisplay.displayed_at.desc(), MediaDisplay.id.desc())
        .limit(10)
    ).scalars().all()

    selections = select_recommendation_rows(
        eligible,
        scores,
        index,
        excluded_ids,
        queued_ids,
        liked_ids,
        limit,
        preferred_genres=user.preferred_genres,
        genre_like_rates=(
            get_focused_genre_like_rates(user_id, db)
            if user.preferred_genres else None
        ),
        recent_ids=recent_ids,
    )

    selected_ids = [index["media_ids"][pick.row] for pick in selections]

    if not selected_ids:
        return []

    media_rows = db.scalars(
        statement.where(Media.id.in_(selected_ids))
    ).all()

    media_by_id = {
        media.id: media
        for media in media_rows
    }

    return [
        (media_by_id[media_id], pick.source)
        for media_id, pick in zip(selected_ids, selections)
        if media_id in media_by_id
    ]
