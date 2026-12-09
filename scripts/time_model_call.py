"""Where does the fixed 6-8 seconds of a model call go? (D-327). Costs about $0.001 in total (a few tiny calls).

Run on the machine that runs FORGE, with the same .env:   python scripts/time_model_call.py [model]
It times, with the model the chat uses (or the one you name):
  A  building a new client (what every call does today)
  B  the first call on that client                  (new connection, sign-in to Google)
  C  a second call on the SAME client               (what a reused client would cost)
  D  a third call on a NEW client                   (what every call costs today)
and the same tiny question each time, so the answer length is not the reason."""
import sys
import time

from dotenv import load_dotenv

load_dotenv()

from agents import gateway  # noqa: E402

model = sys.argv[1] if len(sys.argv) > 1 else gateway.model_for("clarification_chat")


def timed(label, fn):
    t = time.perf_counter()
    out = fn()
    print(f"{label:<44}{time.perf_counter() - t:6.2f} s")
    return out


ask = [("user", "Reply with the single word: ok")]
print(f"provider={gateway.provider()}  model={model}")
client = timed("A  build a client", lambda: gateway._llm(model, "clarification_chat"))
timed("B  first call on it", lambda: client.invoke(ask))
timed("C  second call, same client", lambda: client.invoke(ask))
timed("C2 third call, same client", lambda: client.invoke(ask))
timed("D  call on a brand new client (today)", lambda: gateway._llm(model, "clarification_chat").invoke(ask))
timed("D2 another brand new client", lambda: gateway._llm(model, "clarification_chat").invoke(ask))
