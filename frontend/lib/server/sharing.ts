import "server-only";

export function requestSharingBackend(path: string, method = "GET") {
  const url = process.env.BACKEND_URL;
  const secret = process.env.BACKEND_INTERNAL_SECRET;

  if (!url || !secret) {
    throw new Error("Sharing backend is not configured");
  }

  return fetch(new URL(`/api/shares/${path}`, url), {
    method,
    headers: { "backend-internal-secret": secret },
    cache: "no-store",
  });
}
