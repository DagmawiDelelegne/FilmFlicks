import LoginButtons from "@/components/LoginButtons";

export function SharedSignIn({ callbackUrl, instruction }: { callbackUrl: string; instruction: string }) {
  return (
    <section className="grid min-h-screen place-content-center gap-5 px-6 text-center">
      <LoginButtons callbackUrl={callbackUrl} />
      <p className="text-sm text-white/75">{instruction}</p>
    </section>
  );
}
