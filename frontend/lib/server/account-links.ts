import { getServerSession } from "next-auth";
import { NextResponse } from "next/server";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";

type LinkRequest = {
  path: string;
  body?: Record<string, number | string>;
};

export async function accountLinkRequest(
  method: string,
  build: (userId: number) => LinkRequest | null,
) {
  const session = await getServerSession(authOptions);
  const userId = Number(session?.user?.id);
  if (!Number.isSafeInteger(userId) || userId <= 0) {
    return NextResponse.json({ error: "Sign in to continue." }, { status: 401 });
  }

  const request = build(userId);
  if (!request) {
    return NextResponse.json({ error: "Check your request and try again." }, { status: 400 });
  }
  const backend = process.env.BACKEND_URL;
  const secret = process.env.BACKEND_INTERNAL_SECRET;
  if (!backend || !secret) {
    return NextResponse.json({ error: "Account linking is unavailable." }, { status: 500 });
  }

  try {
    const response = await fetch(`${backend}/api/${request.path}`, {
      method,
      headers: { "Content-Type": "application/json", "backend-internal-secret": secret },
      body: request.body ? JSON.stringify(request.body) : undefined,
      cache: "no-store",
    });
    const data = await response.json();
    if (!response.ok) {
      const error = response.status < 500 && typeof data.detail === "string"
        ? data.detail : "Couldn’t complete that request.";
      return NextResponse.json({ error }, { status: response.status });
    }
    return NextResponse.json(data, { headers: { "Cache-Control": "private, no-store" } });
  } catch {
    return NextResponse.json({ error: "Couldn’t reach FilmFlicks. Try again." }, { status: 502 });
  }
}
