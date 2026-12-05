import Link from "next/link";

export default function ShareNotFound() {
  return (
    <section className="mx-auto grid max-w-md gap-4 px-6 py-16">
      <h1 className="text-2xl font-semibold">This share link is unavailable</h1>
      <Link href="/" className="w-fit text-sm text-purple-300 hover:underline">Back to FilmFlicks</Link>
    </section>
  );
}
