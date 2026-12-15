export type MediaItem = {
    id: number;
    tmdb_id: number;
    media_type : "movie" | "tv";
    is_anime?: boolean;
    title : string;
    overview : string;
    genres : string[];
    thumbnail_url: string;
    release_date : string; 
    vote_average : number;
    streaming_service?: string;
}

export function getMediaDisplayType(item: MediaItem) {
    return item.is_anime ? "ANIME" : item.media_type.toUpperCase();
}


export type RecommendationSource =
    | { mode: "genre_focus"; focused_genre: string }
    | { mode: "mixed" | "exploration" | "cold_start"; focused_genre?: null };

export type RecommendationItem = MediaItem & {
    recommendation?: RecommendationSource;
};

export type FeedbackPaylaod ={
    media_id : number;
    action : "like" | "dislike";
    display?: {
        event_id: string;
        recommendation?: RecommendationSource;
    };
};

export type TitleFeedback = FeedbackPaylaod["action"] | null;
export type SharedTitle = MediaItem & { viewer_feedback: TitleFeedback };

export type PaginatedMediaResponse = {
    items: MediaItem[];
    page: number;
    limit: number;
    has_next: boolean;
    total_pages: number;
}

export type OnboardingStatus = {
    preferred_genres : string[];
    onboarding_completed : boolean;
}


export type Account = {
  id: number;
  email: string;
  email_verified: boolean;
  name: string;
  picture: string;
  created_at: string;
  providers: string[];
};
