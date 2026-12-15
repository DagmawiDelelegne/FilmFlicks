import { accountLinkRequest } from "@/lib/server/account-links";

export function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const otherId = Number(searchParams.get("friend_id"));

  return accountLinkRequest("GET", (userId) => {
    if (!Number.isSafeInteger(otherId) || otherId <= 0 || otherId === userId) return null;
    const params = new URLSearchParams({
      requester_id: String(userId),
      recipient_id: String(otherId),
      page: searchParams.get("page") ?? "1",
      limit: searchParams.get("limit") ?? "12",
    });
    return { path: `mutual-likes?${params}` };
  });
}
