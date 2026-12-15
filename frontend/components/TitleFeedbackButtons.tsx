"use client";

import { Heart, X } from "lucide-react";
import { useState } from "react";
import { setTitleFeedback } from "@/lib/api";
import type { TitleFeedback } from "@/lib/types/media";

const button = "inline-flex min-h-11 items-center justify-center gap-2 rounded-full border px-4 text-sm font-medium transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white disabled:cursor-wait disabled:opacity-60";

export function TitleFeedbackButtons({
  mediaId,
  initialFeedback,
}: {
  mediaId: number;
  initialFeedback: TitleFeedback;
}) {
  const [choice, setChoice] = useState(initialFeedback);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);

  async function choose(action: Exclude<TitleFeedback, null>) {
    if (saving) return;
    const next = choice === action ? null : action;
    setSaving(true);
    setError(false);
    try {
      await setTitleFeedback(mediaId, next);
      setChoice(next);
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-4">
      <div role="group" aria-label="Your feedback" aria-busy={saving} className="flex flex-wrap gap-3">
        <button
          type="button"
          aria-label="Dislike"
          aria-pressed={choice === "dislike"}
          title={choice === "dislike" ? "Remove dislike" : "Dislike"}
          disabled={saving}
          onClick={() => choose("dislike")}
          className={`${button} ${choice === "dislike"
            ? "border-red-600 bg-red-600 text-white hover:bg-red-700"
            : "border-red-400/40 bg-red-500/10 text-red-300 hover:bg-red-500/20"}`}
        >
          <X size={19} aria-hidden="true" />
          {choice === "dislike" ? "Disliked" : "Dislike"}
        </button>
        <button
          type="button"
          aria-label="Like"
          aria-pressed={choice === "like"}
          title={choice === "like" ? "Remove like" : "Like"}
          disabled={saving}
          onClick={() => choose("like")}
          className={`${button} ${choice === "like"
            ? "border-green-700 bg-green-700 text-white hover:bg-green-800"
            : "border-green-400/40 bg-green-500/10 text-green-300 hover:bg-green-500/20"}`}
        >
          <Heart size={18} fill={choice === "like" ? "currentColor" : "none"} aria-hidden="true" />
          {choice === "like" ? "Liked" : "Like"}
        </button>
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-red-300">Couldn’t save your choice. Please try again.</p>}
    </div>
  );
}
