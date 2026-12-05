"use client";

import { useId, useRef, useState } from "react";
import { Share2 } from "lucide-react";
import { ShareLinkField } from "@/components/ShareLinkField";
import { titleSharePath } from "@/lib/sharing";
import type { MediaItem } from "@/lib/types/media";

export function ShareTitleButton({ item, className }: { item: MediaItem; className: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const headingId = useId();
  const [url, setUrl] = useState("");

  if (!item.tmdb_id) return null;

  function openShareDialog() {
    setUrl(new URL(titleSharePath(item.media_type, item.tmdb_id), window.location.origin).href);
    dialog.current?.showModal();
  }

  return (
    <>
      <button
        type="button"
        onClick={openShareDialog}
        aria-haspopup="dialog"
        aria-label={`Share ${item.title}`}
        title="Share title"
        className={className}
      >
        <Share2 size={20} aria-hidden="true" />
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={headingId}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-white/15 bg-neutral-950 p-5 text-white backdrop:bg-black/70"
      >
        <div className="mb-4 flex items-start justify-between gap-4">
          <h2 id={headingId} className="min-w-0 break-words text-lg font-semibold">Share {item.title}</h2>
          <form method="dialog">
            <button className="rounded-lg px-2 py-1 text-sm text-white/70 hover:bg-white/10">Close</button>
          </form>
        </div>
        <p className="mb-4 text-sm text-white/70">Recipients can open this title after signing in.</p>
        {url && <ShareLinkField key={url} url={url} />}
      </dialog>
    </>
  );
}
