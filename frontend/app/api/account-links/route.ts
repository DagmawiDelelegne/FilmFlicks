import { accountLinkRequest } from "@/lib/server/account-links";

export function GET() {
  return accountLinkRequest("GET", (userId) => ({ path: `accounts-links/${userId}` }));
}

export async function POST(request: Request) {
  const body = await request.json().catch(() => null);
  const code = typeof body?.friend_code === "string"
    ? body.friend_code.replace(/[\s-]/g, "").toUpperCase() : "";
  return accountLinkRequest("POST", (userId) => {
    if (!/^[A-F0-9]{12}$/.test(code)) return null;
    return { path: "accounts-links", body: { requester_id: userId, friend_code: code } };
  });
}

async function updateLink(request: Request, method: "PATCH" | "DELETE") {
  const body = await request.json().catch(() => null);
  const otherId = body?.friend_id;
  return accountLinkRequest(method, (userId) => {
    if (!Number.isSafeInteger(otherId) || otherId <= 0 || otherId === userId) return null;
    return {
      path: method === "PATCH" ? "accounts-links" : "accounts-unlink",
      body: { requester_id: otherId, recipient_id: userId },
    };
  });
}

export function PATCH(request: Request) {
  return updateLink(request, "PATCH");
}

export function DELETE(request: Request) {
  return updateLink(request, "DELETE");
}
