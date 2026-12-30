<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## The chat's guide

The chat explains these screens from `lib/agents/guide.py`. When you add, rename or remove a button, link, field, tab or page, change the guide in the
same commit; `test/test_guide.py` fails until you do. When something keeps its name but now does something else, is shown at another time, or a
flow runs in another order, no test can see it: read the entry, FLOWS and CONNECTED again. After that run `python eval/ask_guide.py`.

`src/__tests__/guide.test.tsx` draws the site page for 17 kinds of accounts and sites and checks what the guide says is shown or hidden. After a change to the
guide, write its data again with `python test/test_guide.py`. After a change to the screens or a flow, run `python eval/walk_guide.py`: it walks through
all of FORGE in a browser and lists every difference.
