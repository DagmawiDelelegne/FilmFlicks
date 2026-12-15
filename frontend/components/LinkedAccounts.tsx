"use client";

import Image from "next/image";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Check, ChevronRight, Copy, Unlink, UserPlus, UsersRound } from "lucide-react";
import { updateLink, useAccountLinks, type Connection } from "@/lib/account-links";

const primary = "inline-flex items-center justify-center gap-2 rounded-lg bg-purple-600 px-3.5 py-2.5 text-sm font-medium hover:bg-purple-500 disabled:opacity-50";
const secondary = "rounded-lg px-3 py-2.5 text-sm text-white/75 hover:bg-white/10 hover:text-white disabled:opacity-50";

function FriendPhoto({ person }: { person: Connection }) {
  const [failed, setFailed] = useState(false);
  if (person.picture && !failed) {
    return (
      <Image src={person.picture} alt="" width={40} height={40} unoptimized
        className="h-10 w-10 shrink-0 rounded-full object-cover" onError={() => setFailed(true)} />
    );
  }
  return (
    <span aria-hidden="true" className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-purple-500/20 font-semibold text-purple-200">
      {person.name.charAt(0).toUpperCase()}
    </span>
  );
}

export function LinkedAccounts() {
  const { data, error, refresh } = useAccountLinks();
  const [adding, setAdding] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState("");
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const myCode = data?.friend_code.match(/.{4}/g)?.join("-") ?? "";
  const connections = data?.connections ?? [];

  async function copyCode() {
    setProblem("");
    try {
      await navigator.clipboard.writeText(myCode);
      setMessage("Friend code copied.");
    } catch {
      setMessage("Select your code to copy it manually.");
    }
  }

  async function perform(action: () => Promise<void>, success: string) {
    if (busy) return;
    setBusy(true);
    setProblem("");
    setMessage("");
    try {
      await action();
      setConfirmId(null);
      setMessage(success);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : "Try again.");
    } finally {
      refresh();
      setBusy(false);
    }
  }

  function invite(event: FormEvent) {
    event.preventDefault();
    if (!/^[0-9a-f]{12}$/i.test(code.replace(/[\s-]/g, ""))) {
      setProblem("Enter the 12 characters in your friend’s code.");
      return;
    }
    void perform(async () => {
      await updateLink("POST", { friend_code: code });
      setAdding(false);
      setCode("");
    }, "Request sent. Your friend can accept it in Account.");
  }

  return (
    <section id="linked-accounts" aria-labelledby="links-title"
      className="scroll-mt-24 rounded-2xl border border-white/10 bg-white/5 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="links-title" className="flex items-center gap-3 text-xl font-semibold">
          <UsersRound aria-hidden="true" className="text-purple-300" />
          Linked accounts
        </h2>
        <button type="button" disabled={!data || busy} aria-expanded={adding}
          onClick={() => { setAdding(!adding); setMessage(""); setProblem(""); }}
          className={adding ? secondary : primary}>
          {!adding && <UserPlus size={17} aria-hidden="true" />}
          {adding ? "Cancel" : "Add friend"}
        </button>
      </div>
      <p className="mt-2 text-sm leading-6 text-white/65">
        Once you connect, each of you can see only the titles you both like.
      </p>
      {data && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="text-white/65">Your friend code</span>
          <span className="inline-flex items-center gap-1">
            <code className="select-all font-mono tracking-wider text-purple-200">{myCode}</code>
            <button type="button" onClick={copyCode} aria-label="Copy your friend code" title="Copy code"
              className="rounded-lg p-2 text-purple-300 hover:bg-purple-400/15">
              <Copy size={16} aria-hidden="true" />
            </button>
          </span>
        </div>
      )}
      {adding && (
        <form onSubmit={invite} className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="grid min-w-0 flex-1 gap-2 text-sm">
            Friend’s code
            <input value={code} onChange={(event) => setCode(event.target.value)}
              required maxLength={24} autoComplete="off" spellCheck={false} placeholder="XXXX-XXXX-XXXX"
              className="min-w-0 rounded-lg border border-white/20 bg-black px-3 py-2.5 font-mono uppercase focus:border-purple-400" />
          </label>
          <button className={primary} disabled={busy}>Send request</button>
        </form>
      )}
      {!data && !error && <p role="status" className="mt-4 text-sm text-white/60">Loading connections…</p>}
      {message && <p role="status" className="mt-3 text-sm text-purple-200">{message}</p>}
      {problem && <p role="alert" className="mt-3 text-sm text-red-300">{problem}</p>}
      {error && <p role="alert" className="mt-3 text-sm text-red-300">
        {error} <button onClick={refresh} className="underline">Retry</button>
      </p>}

      {(["incoming", "linked", "outgoing"] as const).map((status) => {
        const people = connections.filter((person) => person.status === status);
        if (!people.length) return null;
        return (
          <div key={status} className="mt-4 border-t border-white/10 pt-4">
            {status !== "linked" && (
              <h3 className="mb-2 text-sm font-medium text-white/65">
                {status === "incoming" ? "Requests received" : "Requests sent"}
              </h3>
            )}
            <ul className="divide-y divide-white/10">
              {people.map((person) => (
                <li key={person.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
                  <div className="flex min-w-0 items-center gap-3">
                    <FriendPhoto person={person} />
                    <span className="break-words font-medium">{person.name}</span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {status === "incoming" && (
                      <button className={primary} disabled={busy} onClick={() => perform(
                        () => updateLink("PATCH", { friend_id: person.id }), "Request accepted.",
                      )}><Check size={16} aria-hidden="true" />Accept</button>
                    )}
                    {status !== "linked" ? (
                      <button className={secondary} disabled={busy} onClick={() => perform(
                        () => updateLink("DELETE", { friend_id: person.id }),
                        status === "incoming" ? "Request declined." : "Request canceled.",
                      )}>{status === "incoming" ? "Decline" : "Cancel request"}</button>
                    ) : confirmId === person.id ? (
                      <>
                        <span className="text-sm">Unlink accounts?</span>
                        <button className={secondary} disabled={busy} onClick={() => setConfirmId(null)}>Cancel</button>
                        <button className="rounded-lg bg-red-600 px-3 py-2 text-sm hover:bg-red-500" disabled={busy}
                          onClick={() => perform(() => updateLink("DELETE", { friend_id: person.id }), "Accounts unlinked.")}>
                          Unlink
                        </button>
                      </>
                    ) : (
                      <>
                        <Link href={`/matches?friend=${person.id}`}
                          className="inline-flex items-center gap-1 rounded-lg py-2 text-sm font-medium text-purple-300 hover:text-purple-200">
                          View mutual likes <ChevronRight size={16} aria-hidden="true" />
                        </Link>
                        <button aria-label={`Unlink from ${person.name}`} title="Unlink" className={secondary}
                          onClick={() => setConfirmId(person.id)}>
                          <Unlink size={17} aria-hidden="true" />
                        </button>
                      </>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
