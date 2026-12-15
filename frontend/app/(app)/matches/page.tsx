"use client";

import { Suspense, useEffect, useId, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { DetailsCard } from "@/components/DetailsCard";
import { MediaCard } from "@/components/MediaCard";
import { ShareLikedList } from "@/components/ShareLikedList";
import { ShareTitleButton } from "@/components/ShareTitleButton";
import Pagination from "@/components/Pagination";
import { getLikedMedia, unlikeMedia } from "@/lib/api";
import { getMutualLikes, useAccountLinks, type Connection } from "@/lib/account-links";
import { MediaItem } from "@/lib/types/media";
import { useSession } from "next-auth/react";
import { Heart, UsersRound, X } from "lucide-react";

const PAGE_SIZE = 12;

export default function MatchesPage() {
  return <Suspense fallback={<p className="p-6">Loading likes…</p>}><LikedPage /></Suspense>;
}

function LikedPage() {
  const { data: session } = useSession();
  const friend = useSearchParams().get("friend");
  const mutual = friend !== null;
  const tab = "inline-flex items-center gap-2 border-b-2 px-1 pb-3 text-sm font-medium";
  const current = "border-purple-400 text-purple-200";
  const inactive = "border-transparent text-white/60 hover:text-white";
  if (!session?.user?.id) return null;

  return (
    <section key={session.user.id} className="p-4 sm:p-6">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-bold">Liked</h1>
        {!mutual && <ShareLikedList />}
      </div>
      <nav aria-label="Liked lists" className="mb-6 flex gap-6 border-b border-white/15">
        <Link href="/matches" aria-current={!mutual ? "page" : undefined}
          className={`${tab} ${mutual ? inactive : current}`}>
          <Heart size={18} aria-hidden="true" /> My likes
        </Link>
        <Link href="/matches?friend=all" aria-current={mutual ? "page" : undefined}
          className={`${tab} ${mutual ? current : inactive}`}>
          <UsersRound size={18} aria-hidden="true" /> Mutual likes
        </Link>
      </nav>
      {mutual ? <MutualLikes selected={friend} /> : <LikedGrid />}
    </section>
  );
}

function MutualLikes({ selected }: { selected: string }) {
  const { data, error, refresh } = useAccountLinks();
  if (error) return <p role="alert">{error} <button className="underline" onClick={refresh}>Retry</button></p>;
  if (!data) return <p role="status">Loading linked accounts…</p>;

  const friends = data.connections.filter((person) => person.status === "linked");
  const friend = selected === "all" ? friends[0] : friends.find((person) => String(person.id) === selected);
  return (
    <>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        {friends.length === 0 ? (
          <p className="text-white/70">Link accounts with a friend to see the titles you both like.</p>
        ) : (
          <nav aria-label="Choose a friend" className="flex min-w-0 flex-wrap gap-2">
            {friends.map((person) => (
              <Link href={`/matches?friend=${person.id}`} key={person.id}
                aria-current={friend?.id === person.id ? "page" : undefined}
                className={`rounded-full px-4 py-2 text-sm font-medium break-words ${friend?.id === person.id
                  ? "bg-purple-500/30 text-purple-100 ring-1 ring-purple-400/60"
                  : "bg-white/10 text-white/75 hover:bg-white/15"}`}>
                {person.name}
              </Link>
            ))}
          </nav>
        )}
        <Link href="/account#linked-accounts" className="text-sm text-purple-300 hover:underline">
          {friends.length ? "Manage linked accounts" : "Link accounts"}
        </Link>
      </div>
      {friend ? <LikedGrid key={friend.id} friend={friend} /> : friends.length > 0 && (
        <p className="text-white/70">This connection is no longer available. Choose another friend.</p>
      )}
    </>
  );
}

function LikedGrid({ friend }: { friend?: Connection }) {
  const { data: session, status } = useSession();
  const [error, setError] = useState("");
  const [matches, setMatches] = useState<MediaItem[]>([]);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(0);
  const [reloadCount, setReloadCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [selectedMatch, setSelectedMatch] = useState<MediaItem | null>(null);
  const detailsTitleId = useId();

  async function handleRemove(item: MediaItem) {
    if (!session?.user?.id) return;

    try {
      await unlikeMedia(item.id);

      setReloadCount((count) => count + 1);

      if (selectedMatch?.id === item.id) {
        setSelectedMatch(null);
      }
    } catch {
      setError("Couldn’t remove this title. Please try again.");
    }
  }

  useEffect(() => {
    let cancelled = false;

    async function loadMatches() {
      try {
        const data = friend
          ? await getMutualLikes(friend.id, page, PAGE_SIZE)
          : await getLikedMedia(page, PAGE_SIZE);
        if (cancelled) return;
        if (page > Math.max(1, data.total_pages)) {
          setPage(Math.max(1, data.total_pages));
          return;
        }
        setMatches(data.items);
        setTotalPages(data.total_pages);
        setError("");
      } catch {
        if (cancelled) return;
        setMatches([]);
        setSelectedMatch(null);
        setTotalPages(0);
        setError(friend ? "Couldn’t load your mutual likes." : "Couldn’t load your likes.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    if (status === "authenticated" && session?.user?.id) {
      loadMatches();
    }

    return () => {
      cancelled = true;
    };
  }, [status, session?.user?.id, page, reloadCount, friend]);

  if (status === "unauthenticated") return null;
  if (status === "loading" || loading) return <div className="min-h-screen p-6 text-white">Loading...</div>;

  return (
    <>
      {error && <p role="alert" className="mb-4 text-red-300">
        {error} <button className="underline" onClick={() => setReloadCount((count) => count + 1)}>Retry</button>
      </p>}
      {!error && matches.length === 0 && (
        <p className="text-sm text-white/70">
          {friend ? `You and ${friend.name} haven’t liked any of the same titles yet.` : "No liked media yet."}
        </p>
      )}
      <div className="grid gap-6 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
        {matches.map((item) => (
          <div key={item.id} className="relative">
            <MediaCard
              item={item}
              onClick={() => setSelectedMatch(item)}
            />
            <ShareTitleButton
              item={item}
              className="absolute left-3 top-3 z-10 grid h-9 w-9 place-items-center rounded-md bg-black/70 text-white ring-1 ring-white/20 hover:bg-black focus-visible:outline-2 focus-visible:outline-white"
            />
            {!friend && <button
              type="button"
              onClick={(event) => {
                event.stopPropagation();
                handleRemove(item);
              }}
              className="absolute right-3 top-3 z-10 flex items-center gap-1 rounded-md bg-black/70 px-3 py-2 text-sm font-medium text-white ring-1 ring-white/20 transition hover:bg-red-600 focus:outline-none focus:ring-2 focus:ring-red-300"
              aria-label={`Remove ${item.title} from liked media`}
            >
              <X className="h-4 w-4" aria-hidden="true" />
              Remove
            </button>}
          </div>
        ))}
      </div>

      <Pagination page={page} totalPages={totalPages} loading={loading}
        onChange={(number) => { if (number !== page) { setLoading(true); setPage(number); } }} />

      {selectedMatch ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 sm:p-6"
          onClick={() => setSelectedMatch(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby={detailsTitleId}
            className="w-full max-w-5xl max-h-[calc(100vh-4rem)] overflow-y-auto"
            onClick={(event) => event.stopPropagation()}
          >
            <DetailsCard
              item={selectedMatch}
              titleId={detailsTitleId}
              onClose={() => setSelectedMatch(null)}
              opaque
            />
          </div>
        </div>
      ) : null}
    </>
  );
}
