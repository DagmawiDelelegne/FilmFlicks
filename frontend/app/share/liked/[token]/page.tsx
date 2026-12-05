import Image from "next/image";
import Link from "next/link";
import { getServerSession } from "next-auth";
import { notFound, redirect } from "next/navigation";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { SharedSignIn } from "@/app/share/SharedSignIn";
import { requestSharingBackend } from "@/lib/server/sharing";
import { likedListSharePath, sharedPosterUrl, titleSharePath } from "@/lib/sharing";
import { getMediaDisplayType, type PaginatedMediaResponse } from "@/lib/types/media";

const PAGE_SIZE = 12;
const UUID_V4 = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/i;

export default async function SharedLikedListPage({
  params,
  searchParams,
}: {
  params: Promise<{ token: string }>;
  searchParams: Promise<{ page?: string | string[] }>;
}) {
  const { token } = await params;
  if (!UUID_V4.test(token)) notFound();

  const { page: requestedPage } = await searchParams;
  const page = typeof requestedPage === "string" && /^[1-9]\d{0,5}$/.test(requestedPage)
    && Number(requestedPage) <= 100_000
    ? Number(requestedPage)
    : 1;
  const basePath = likedListSharePath(token);
  const pagePath = (number: number) => number === 1 ? basePath : `${basePath}?page=${number}`;

  const session = await getServerSession(authOptions);
  if (!session?.user?.id) {
    return <SharedSignIn callbackUrl={pagePath(page)} instruction="Sign in to view this shared liked list." />;
  }

  const query = new URLSearchParams({
    viewer_id: String(session.user.id),
    page: String(page),
    limit: String(PAGE_SIZE),
  });
  const response = await requestSharingBackend(`liked-list/${token}?${query}`);
  if (response.status === 404 || response.status === 401) notFound();
  if (!response.ok) throw new Error("Unable to load the shared list");
  const list: PaginatedMediaResponse = await response.json();

  if (page > Math.max(1, list.total_pages)) redirect(pagePath(Math.max(1, list.total_pages)));

  return (
    <section className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <Link href="/discovery" className="text-sm text-purple-300 hover:underline">Back to Discovery</Link>
      <h1 className="my-6 text-2xl font-semibold">Shared liked list</h1>
      {list.items.length > 0 ? (
        <ul className="grid gap-3 sm:grid-cols-2">
          {list.items.map((item) => (
            <li key={item.id}>
              <Link
                href={titleSharePath(item.media_type, item.tmdb_id)}
                prefetch={false}
                className="flex h-full items-center gap-3 rounded-xl border border-white/10 bg-white/5 p-3 hover:bg-white/10"
              >
                <Image
                  src={sharedPosterUrl(item.thumbnail_url)}
                  alt=""
                  width={48}
                  height={72}
                  className="aspect-[2/3] w-12 shrink-0 rounded object-cover"
                />
                <span className="min-w-0">
                  <span className="block break-words font-medium">{item.title}</span>
                  <span className="mt-1 block text-xs text-white/60">
                    {[getMediaDisplayType(item), item.release_date.slice(0, 4)].filter(Boolean).join(" · ")}
                  </span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-white/70">There are no titles in this liked list yet.</p>}

      {list.total_pages > 1 && (
        <nav aria-label="Liked list pages" className="mt-6 flex items-center justify-center gap-4 text-sm">
          {page > 1 && <Link href={pagePath(page - 1)} prefetch={false} className="text-purple-300 hover:underline">Previous</Link>}
          <span className="text-white/70">Page {page} of {list.total_pages}</span>
          {list.has_next && <Link href={pagePath(page + 1)} prefetch={false} className="text-purple-300 hover:underline">Next</Link>}
        </nav>
      )}
    </section>
  );
}
