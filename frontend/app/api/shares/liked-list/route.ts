import { getServerSession } from "next-auth";
import { NextResponse } from "next/server";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { requestSharingBackend } from "@/lib/server/sharing";

const headers = { "Cache-Control": "private, no-store" };

async function handleShare(request: Request) {
  const session = await getServerSession(authOptions);
  const userId = session?.user?.id;
  if (!userId) {
    return NextResponse.json({ error: "Sign in to share your list." }, { status: 401, headers });
  }

  if (request.method !== "GET") {
    const appOrigin = new URL(process.env.NEXTAUTH_URL ?? request.url).origin;
    if (request.headers.get("origin") !== appOrigin) {
      return NextResponse.json({ error: "Invalid request origin." }, { status: 403, headers });
    }
  }

  try {
    const response = await requestSharingBackend(`liked-list/users/${userId}`, request.method);
    if (!response.ok) {
      return NextResponse.json(
        { error: "Unable to update or load list sharing." },
        { status: response.status, headers },
      );
    }

    return NextResponse.json(await response.json(), { headers });
  } catch {
    return NextResponse.json({ error: "The sharing service is unavailable." }, { status: 502, headers });
  }
}

export { handleShare as GET, handleShare as POST, handleShare as DELETE };
