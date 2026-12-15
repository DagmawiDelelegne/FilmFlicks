import Image from "next/image";
import Link from "next/link";
import { getServerSession } from "next-auth";
import { notFound } from "next/navigation";
import { authOptions } from "@/app/api/auth/[...nextauth]/route";
import { SharedSignIn } from "@/app/share/SharedSignIn";
import { DetailsCard } from "@/components/DetailsCard";
import { TitleFeedbackButtons } from "@/components/TitleFeedbackButtons";
import { requestSharingBackend } from "@/lib/server/sharing";
import { sharedPosterUrl, titleSharePath } from "@/lib/sharing";
import type { SharedTitle } from "@/lib/types/media";

export default async function SharedTitlePage({
  params,
}: {
  params: Promise<{ mediaType: string; tmdbId: string }>;
}) {
  const { mediaType, tmdbId } = await params;
  const id = Number(tmdbId);
  if ((mediaType !== "movie" && mediaType !== "tv") || !/^[1-9]\d{0,9}$/.test(tmdbId) || id > 2_147_483_647) {
    notFound();
  }

  const session = await getServerSession(authOptions);
  if (!session?.user?.id) {
    return <SharedSignIn callbackUrl={titleSharePath(mediaType, id)} instruction="Sign in to view this shared title." />;
  }

  const query = new URLSearchParams({ viewer_id: String(session.user.id) });
  const response = await requestSharingBackend(`titles/${mediaType}/${id}?${query}`);
  if (response.status === 404 || response.status === 401) notFound();
  if (!response.ok) throw new Error("Unable to load the shared title");
  const item: SharedTitle = await response.json();

  return (
    <section className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <Link href="/discovery" className="mb-6 inline-block text-sm text-purple-300 hover:underline">Back to Discovery</Link>
      <div className="grid items-start gap-6 md:grid-cols-[minmax(10rem,15rem)_1fr]">
        <Image
          src={sharedPosterUrl(item.thumbnail_url)}
          alt={`${item.title} poster`}
          width={240}
          height={360}
          className="mx-auto aspect-[2/3] w-full max-w-60 rounded-xl bg-white/5 object-cover"
        />
        <DetailsCard
          item={item}
          opaque
          actions={
            <TitleFeedbackButtons
              key={item.id}
              mediaId={item.id}
              initialFeedback={item.viewer_feedback}
            />
          }
        />
      </div>
    </section>
  );
}
