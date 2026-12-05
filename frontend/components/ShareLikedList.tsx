"use client";

import { useId, useRef, useState } from "react";
import { Share2 } from "lucide-react";
import { ShareLinkField } from "@/components/ShareLinkField";
import { likedListSharePath } from "@/lib/sharing";

export function ShareLikedList() {
  const dialog = useRef<HTMLDialogElement>(null);
  const headingId = useId();
  const [url, setUrl] = useState<string | null | undefined>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function updateShare(method: "GET" | "POST" | "DELETE") {
    setPending(true);
    setError("");

    try {
      const response = await fetch("/api/shares/liked-list", { method, cache: "no-store" });
      if (!response.ok) throw new Error("Unable to access list sharing");

      const { token }: { token: string | null } = await response.json();
      setUrl(token ? new URL(likedListSharePath(token), window.location.origin).href : null);
    } catch {
      setError("Couldn’t update or load sharing. Please try again.");
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        disabled={pending}
        onClick={() => {
          setUrl(undefined);
          dialog.current?.showModal();
          void updateShare("GET");
        }}
        className="inline-flex items-center gap-2 rounded-lg bg-white/10 px-4 py-2 text-sm font-medium hover:bg-white/20 disabled:opacity-50"
      >
        <Share2 size={16} aria-hidden="true" />
        Share liked list
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={headingId}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-2xl border border-white/15 bg-neutral-950 p-5 text-white backdrop:bg-black/70"
      >
        <div className="mb-4 flex items-center justify-between gap-4">
          <h2 id={headingId} className="text-lg font-semibold">Share your liked list</h2>
          <form method="dialog">
            <button className="rounded-lg px-2 py-1 text-sm text-white/70 hover:bg-white/10">Close</button>
          </form>
        </div>
        <p className="mb-4 text-sm leading-6 text-white/70">
          Anyone who signs in and has this link can see your current liked titles, including future changes.
        </p>
        {pending && <p role="status" className="mb-3 text-sm text-white/70">Updating sharing…</p>}
        {error && <p role="alert" className="mb-3 text-sm text-red-300">{error}</p>}
        {url ? (
          <>
            <ShareLinkField key={url} url={url} />
            <button
              type="button"
              disabled={pending}
              onClick={() => void updateShare("DELETE")}
              className="rounded-lg border border-white/20 px-4 py-2 text-sm hover:bg-white/10 disabled:opacity-50"
            >
              Turn off sharing
            </button>
          </>
        ) : url === null ? (
          <button
            type="button"
            disabled={pending}
            onClick={() => void updateShare("POST")}
            className="rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium hover:bg-purple-500 disabled:opacity-50"
          >
            Create share link
          </button>
        ) : error ? (
          <button type="button" onClick={() => void updateShare("GET")} className="text-sm text-purple-300 underline">
            Try again
          </button>
        ) : null}
      </dialog>
    </>
  );
}
