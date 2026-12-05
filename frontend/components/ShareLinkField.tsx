"use client";

import { useState } from "react";

export function ShareLinkField({ url }: { url: string }) {
  const [message, setMessage] = useState("");

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(url);
      setMessage("Link copied.");
    } catch {
      setMessage("Select and copy the link manually.");
    }
  }

  return (
    <div className="grid gap-2">
      <label className="grid gap-1.5 text-sm text-white/80">
        Share link
        <input
          readOnly
          value={url}
          onFocus={(event) => event.currentTarget.select()}
          className="min-w-0 rounded-lg border border-white/20 bg-black px-3 py-2.5 text-sm text-white"
        />
      </label>
      <button
        type="button"
        onClick={copyLink}
        className="w-fit rounded-lg bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-500"
      >
        Copy link
      </button>
      <p role="status" className="min-h-5 text-sm text-white/75">{message}</p>
    </div>
  );
}
