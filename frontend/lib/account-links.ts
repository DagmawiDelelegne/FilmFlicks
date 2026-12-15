import { useEffect, useState } from "react";
import type { PaginatedMediaResponse } from "./types/media";

export type Connection = {
  id: number;
  name: string;
  picture: string;
  status: "linked" | "incoming" | "outgoing";
};

type AccountLinks = { friend_code: string; connections: Connection[] };

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...options });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Couldn’t load linked accounts.");
  return data;
}

export function updateLink(
  method: "POST" | "PATCH" | "DELETE",
  body: { friend_code: string } | { friend_id: number },
) {
  return request<void>("/api/account-links", {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getMutualLikes(friendId: number, page: number, limit: number) {
  const params = new URLSearchParams({
    friend_id: String(friendId), page: String(page), limit: String(limit),
  });
  return request<PaginatedMediaResponse>(`/api/mutual-likes?${params}`);
}

export function useAccountLinks() {
  const [data, setData] = useState<AccountLinks | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let controller: AbortController | undefined;
    async function load() {
      if (document.visibilityState !== "visible") return;
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      try {
        const result = await request<AccountLinks>("/api/account-links", { signal });
        if (signal.aborted) return;
        setData(result);
        setError("");
      } catch {
        if (!signal.aborted) setError("Couldn’t load linked accounts.");
      }
    }
    void load();
    document.addEventListener("visibilitychange", load);
    const interval = window.setInterval(load, 30000);
    return () => {
      controller?.abort();
      document.removeEventListener("visibilitychange", load);
      window.clearInterval(interval);
    };
  }, [version]);

  return { data, error, refresh: () => setVersion((value) => value + 1) };
}
