import type { MediaItem } from "@/lib/types/media";

export function titleSharePath(mediaType: MediaItem["media_type"], tmdbId: number) {
  return `/share/title/${mediaType}/${tmdbId}`;
}

export function likedListSharePath(token: string) {
  return `/share/liked/${token}`;
}

export function sharedPosterUrl(url: string) {
  return url.startsWith("https://image.tmdb.org/t/p/")
    ? url
    : "/thumbnail_resources/not_found_cat.png";
}
