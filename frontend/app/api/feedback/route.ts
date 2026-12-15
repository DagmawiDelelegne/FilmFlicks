import { NextResponse } from "next/server";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { getServerSession } from "next-auth";

const backendUrl = process.env.BACKEND_URL;
const backendSecret = process.env.BACKEND_INTERNAL_SECRET;

function missingBackendEnvResponse() {
  return NextResponse.json(
    { error: "Backend environment variables are missing" },
    { status: 500 }
  );
}

async function handleFeedback(request: Request) {
  const session = await getServerSession(authOptions);
  if (!session?.user?.id) {
    return NextResponse.json({ error: "Unauthenticated" }, { status: 401 });
  }
  if (!backendUrl || !backendSecret) return missingBackendEnvResponse();

  const { media_id, action, display } = (await request.json().catch(() => null)) ?? {};
  const swipe = request.method === "POST";
  if (!Number.isSafeInteger(media_id) || media_id <= 0 || media_id > 2_147_483_647 ||
      (action !== "like" && action !== "dislike" && (swipe || action !== null))) {
    return NextResponse.json({ error: "Invalid feedback" }, { status: 400 });
  }

  const res = await fetch(`${backendUrl}/api/feedback`, {
    method: request.method,
    headers: {
      "Content-Type": "application/json",
      "backend-internal-secret": backendSecret,
    },
    body: JSON.stringify({
      user_id: session.user.id,
      media_id,
      feedback: action,
      display: swipe ? display : undefined,
    }),
  });
  if (!res.ok) {
    return NextResponse.json({ error: "Failed to send feedback" }, { status: res.status });
  }
  return NextResponse.json(await res.json());
}

export { handleFeedback as POST, handleFeedback as PUT };
