// D:\FYP\FORGE-1\frontend\src\components\clarification\ChatThread.tsx
"use client";

import { useEffect, useRef, useState } from "react";
import { ChatData } from "@/types/request";

interface ChatThreadProps {
  chat: ChatData;
  busy: boolean;
  error: string | null;
  streamed?: string;               // the reply as far as it has been written, while FORGE is still writing it
  lines: string[];                 // FORGE's "Checking: ..." / "Saved: ..." lines while it works on a reply
  onSend: (text: string) => Promise<boolean>;   // false: the send failed, so the words stay in the box
}

/** The clarification chat (forge-chatbot plan, Day 7): the owner's words and FORGE's replies, quick replies under the
 * last FORGE message, and a box to type in. Render it with key={request_id} so a new request starts clean. */
/** Shows a finished reply word by word (about a second at most), for replies that did not stream from the model. */
function Reveal({ text }: { text: string }) {
  const words = text.split(/(\s+)/);
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (shown >= words.length) return;
    const step = Math.max(1, Math.ceil(words.length / 40));
    const id = window.setTimeout(() => setShown((n) => Math.min(words.length, n + step)), 25);
    return () => window.clearTimeout(id);
  }, [shown, words.length]);
  return <>{words.slice(0, shown).join("")}</>;
}

export function ChatThread({ chat, busy, error, streamed = "", lines, onSend }: ChatThreadProps) {
  const [opened] = useState(chat.messages.length);   // messages that were there when the chat opened are not animated
  const [text, setText] = useState("");
  const [pending, setPending] = useState("");     // the message just sent, shown until FORGE's reply arrives
  const endRef = useRef<HTMLDivElement>(null);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const left = chat.owner_messages_left;

  // the newest message (or the working line) stays in view
  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [chat.messages.length, busy, lines.length, streamed]);

  // the box grows with what is typed, up to about eight lines; only then does a scrollbar appear
  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    box.style.height = "auto";
    const max = 8 * 24 + 24;
    box.style.height = `${Math.min(box.scrollHeight, max)}px`;
    box.style.overflowY = box.scrollHeight > max ? "auto" : "hidden";
  }, [text]);

  const send = async (value: string) => {
    const clean = value.trim();
    if (!clean || busy || left <= 0) return;
    setPending(clean);
    setText("");                                  // the box empties at once: the words now show above as sent
    const sent = await onSend(clean);
    setPending("");
    if (!sent) setText((now) => now || value);    // a failed send puts the words back, unless something new was typed
  };

  return (
    <section aria-label="Chat with FORGE" className="animate-rise">
      <ol className="space-y-4" data-testid="chat-messages">
        {chat.messages.map((m, i) => (
          <li key={i} className={m.who === "owner" ? "flex justify-end" : "flex justify-start"}>
            <p
              className={
                m.who === "owner"
                  ? "max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-ink px-4 py-3 text-[15px] leading-relaxed text-paper"
                  : "max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-bl-sm border border-line bg-surface px-4 py-3 text-[15px] leading-relaxed text-ink"
              }
            >
              {m.who === "forge" && !busy && !streamed && i >= opened && i === chat.messages.length - 1
                ? <Reveal key={m.text} text={m.text} /> : m.text}
            </p>
          </li>
        ))}
        {busy && pending && (
          <li className="flex justify-end">
            <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-ink px-4 py-3 text-[15px] leading-relaxed text-paper">
              {pending}
            </p>
          </li>
        )}
        {busy && streamed && (
          <li className="flex justify-start" data-testid="chat-streaming">
            <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-bl-sm border border-line bg-surface px-4 py-3 text-[15px] leading-relaxed text-ink">
              {streamed}
            </p>
          </li>
        )}
        {busy && !streamed && (
          <li className="flex justify-start" role="status" aria-live="polite">
            <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-line bg-surface px-4 py-3 text-[14px] text-ink-muted">
              <span aria-hidden="true" className="mr-2 inline-flex gap-1 align-middle">
                {[0, 1, 2].map((i) => (
                  <span key={i} className="h-1.5 w-1.5 animate-pulse-soft rounded-full bg-ember" style={{ animationDelay: `${i * 180}ms` }} />
                ))}
              </span>
              {lines.length > 0 ? lines[lines.length - 1] : "FORGE is thinking"}
            </div>
          </li>
        )}
      </ol>
      <div ref={endRef} />

      {!busy && chat.quick_replies.length > 0 && left > 0 && (
        <div className="mt-5 flex flex-wrap gap-2" data-testid="chat-quick-replies">
          {chat.quick_replies.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => send(q)}
              className="rounded-full border border-line bg-paper px-4 py-2 text-[14px] text-ink transition-colors duration-200 hover:border-ember/60 hover:text-ember-strong"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {error && (
        <p role="alert" className="mt-5 rounded-lg bg-alert-soft px-4 py-3 text-[14px] text-alert">
          {error}
        </p>
      )}

      <div className="mt-6">
        <label htmlFor="chat-text" className="sr-only">Your message to FORGE</label>
        <textarea
          id="chat-text"
          ref={boxRef}
          rows={3}
          maxLength={2000}
          value={text}
          disabled={busy || left <= 0}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(text);
            }
          }}
          placeholder={left > 0 ? "Write your answer, or ask FORGE anything about your site" : "FORGE has what it needs: see the summary"}
          className="block w-full resize-none overflow-hidden rounded-lg border border-line bg-surface px-4 py-3 text-[15px] leading-6 text-ink placeholder:text-ink-faint focus:border-ember/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-ember/40"
        />
        <div className="mt-3 flex items-center justify-between gap-4">
          {/* the count only matters near the end; earlier it just makes people hurry (D-452) */}
          <p className="text-[13px] text-ink-faint">
            {left > 0 && left <= 3 ? `FORGE will sum up after ${left} more ${left === 1 ? "message" : "messages"}.` : ""}
          </p>
          <button
            type="button"
            disabled={busy || left <= 0 || text.trim().length === 0}
            onClick={() => send(text)}
            className="rounded-lg bg-ink px-5 py-2.5 text-[14px] font-medium text-paper transition-all duration-200 hover:bg-ember-strong active:translate-y-px disabled:cursor-not-allowed disabled:bg-surface-sunk disabled:text-ink-faint"
          >
            Send
          </button>
        </div>
      </div>
    </section>
  );
}
