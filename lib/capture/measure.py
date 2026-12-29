"""What code can measure on a page: pictures, colours, fonts, sections and signs of features. No model is used here."""
import re

from lib.capture.visit import Clock

TILE = 1800                            # one very tall picture is too small for a model to read, so it is cut in pieces
MAX_TILES, MAX_PHONE_TILES, MAX_HEIGHT = 5, 2, 9_000
PHONE = {"width": 390, "height": 844}

_SCROLL = """async most => { const wait = ms => new Promise(r => setTimeout(r, ms)), end = Date.now() + 9000;
for (let y = 0; y < Math.min(document.documentElement.scrollHeight, most) && Date.now() < end; y += 700) { scrollTo(0, y); await wait(120) }
await wait(400); scrollTo(0, 0);
await Promise.race([wait(5000), Promise.all([document.fonts.ready, ...[...document.images].filter(i => i.getBoundingClientRect().top < most).map(i => i.decode().catch(() => 0))])]);
await wait(300) }"""

_MEASURE = r"""most => { const W = innerWidth, rgb = s => { const m = (s || '').match(/[\d.]+/g); return m && (m.length < 4 || +m[3] > .5) ? m.slice(0, 3).map(Number) : null };
const add = (o, k, n) => { if (k) o[k] = (o[k] || 0) + n }, back = {}, text = {}, button = {}, heads = {}, bodies = {}, headSizes = {}, bodySizes = {}, radius = {};
let shadows = 0, cards = 0; const all = [...document.body.querySelectorAll('*')].slice(0, 6000);
const root = rgb(getComputedStyle(document.body).backgroundColor) || rgb(getComputedStyle(document.documentElement).backgroundColor) || [255, 255, 255];
add(back, root, W * Math.min(document.documentElement.scrollHeight, most));
for (const e of all) { const r = e.getBoundingClientRect(), s = getComputedStyle(e); if (r.width < 4 || r.height < 4 || r.top > most || s.visibility === 'hidden') continue;
  const bg = rgb(s.backgroundColor), click = e.matches('button,a,[role=button],input[type=submit]') && r.height > 24 && r.height < 90 && r.width > 50 && r.width < 420;
  if (bg) { const area = Math.max(0, Math.min(r.right, W) - Math.max(r.left, 0)) * r.height; add(back, bg, area); let up = e.parentElement;   // it hides what is behind it
    while (up && !rgb(getComputedStyle(up).backgroundColor)) up = up.parentElement; add(back, up ? rgb(getComputedStyle(up).backgroundColor) : root, -area); if (click && String(bg) !== String(root)) { add(button, bg, 1); add(radius, Math.min(parseFloat(s.borderRadius) || 0, 99), 1) } }
  if (r.width > 120 && r.width < 700 && r.height > 80 && r.height < 800 && (bg || s.boxShadow !== 'none')) { cards++; if (s.boxShadow !== 'none') shadows++ }
  const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.data.trim()).join('').length; if (!own) continue;
  const font = s.fontFamily.split(',')[0].replace(/["']/g, '').trim(), size = Math.round(parseFloat(s.fontSize));
  add(text, rgb(s.color), own); if (/^H[1-3]$/.test(e.tagName)) { add(heads, font, own); add(headSizes, e.tagName.toLowerCase() + ' ' + size, own) } else { add(bodies, font, own); add(bodySizes, size, own) } }
const blocks = e => [...e.children].filter(c => { const r = c.getBoundingClientRect(), s = getComputedStyle(c); return r.height >= 60 && r.width >= W * .55 && s.visibility !== 'hidden' && s.position !== 'fixed' && !/^(SCRIPT|STYLE)$/.test(c.tagName) });
const found = [], split = (e, deep) => { const r = e.getBoundingClientRect(), kids = blocks(e);
  if (deep < 14 && kids.length && (kids.length === 1 ? kids[0].getBoundingClientRect().height > r.height * .8 : r.height > 1300 || e === document.body || e.matches('main,#root,#__next,#app'))) return kids.forEach(k => split(k, deep + 1));
  found.push(e) }; split(document.body, 0);
const sections = found.filter(e => e.getBoundingClientRect().top + scrollY < most).slice(0, 30).map(e => { const r = e.getBoundingClientRect(); let columns = 1, items = 0;
  for (const g of [e, ...e.querySelectorAll('*')].slice(0, 800)) { const k = [...g.children].map(c => c.getBoundingClientRect()).filter(q => q.width > 90 && q.height > 50);
    if (k.length < 2 || k.length <= items) continue; const near = k.filter(q => Math.abs(q.width - k[0].width) < 8); if (near.length < k.length * .8) continue;
    const row = k.filter(q => Math.abs(q.top - k[0].top) < 8 && q.left < W).length; if (row > 1) { columns = row; items = k.length } }
  const h = e.querySelector('h1,h2,h3'), n = q => e.querySelectorAll(q).length;
  return { tag: e.tagName.toLowerCase(), top: Math.round(r.top + scrollY), height: Math.round(r.height), heading: h ? h.innerText.trim().slice(0, 60) : '', columns, items,
    pictures: n('img,picture,video'), buttons: n('button,[role=button]'), fields: n('input,select,textarea'), background: String(rgb(getComputedStyle(e).backgroundColor) || '') } });
const has = q => { try { return !!document.querySelector(q) } catch { return false } }, words = document.body.innerText.slice(0, 60000), links = [...document.querySelectorAll('a,button')].map(a => (a.innerText + ' ' + (a.getAttribute('aria-label') || '') + ' ' + (a.getAttribute('href') || '')).slice(0, 120)).join('\n');
const signs = { search: has('input[type=search],[role=search],input[placeholder*="search" i]') || /\bsearch\b/i.test(links), cart: /\b(cart|basket|shopping bag)\b/i.test(links), wishlist: /wishlist|favou?rites/i.test(links),
  'sign-in link': /\b(log ?in|sign ?in|my account|\/account)\b/i.test(links), map: has('iframe[src*="google.com/maps"],iframe[src*="openstreetmap"],.leaflet-container,.mapboxgl-map'),
  'booking or reservation': /\b(book (now|a|an)|reserv|appointment)/i.test(links), 'online ordering': /order (now|online)|start order|delivery/i.test(links), newsletter: /newsletter|subscribe/i.test(words) && has('input[type=email]'),
  'contact form': [...document.forms].some(f => f.querySelector('textarea')), 'chat button': has('iframe[src*="tawk"],iframe[src*="intercom"],iframe[src*="crisp"],[id*="chat-widget" i],[class*="chat-widget" i]'),
  'WhatsApp link': /wa\.me|whatsapp/i.test(links), 'language switch': /\b(english|urdu|اردو|العربية|language)\b/i.test(links), slider: has('.swiper,.slick-slider,[class*="carousel" i],[aria-roledescription=carousel]'),
  video: has('video,iframe[src*="youtube"],iframe[src*="vimeo"]'), 'filters or sorting': /\b(filter|sort by)\b/i.test(words), 'questions that open': has('details,[class*="accordion" i]'),
  'social links': /instagram\.com|facebook\.com|tiktok\.com/i.test(links), 'app download': /play\.google\.com|apps\.apple\.com/i.test(links), blog: /\/(blog|news|journal)\b/i.test(links) };
return { back, text, button, heads, bodies, headSizes, bodySizes, radius, root: String(root), shadows, cards, sections, signs: Object.keys(signs).filter(k => signs[k]),
  title: document.title.slice(0, 120), language: document.documentElement.lang || '', direction: getComputedStyle(document.body).direction, height: document.documentElement.scrollHeight,
  painted: !!document.querySelector('canvas') || words.length < 200 } }"""


def _rgb(key: str) -> tuple[int, ...]:
    return tuple(min(255, round(float(v))) for v in key.split(","))


def grouped(counts: dict[str, float], most: int) -> list[str]:
    """The colours that count for most, nearly equal ones joined, as #rrggbb."""
    groups: list[list] = []
    for key, weight in sorted(counts.items(), key=lambda item: -item[1]):
        if weight <= 0:                                    # fully hidden behind something else
            continue
        colour = _rgb(key)
        near = next((g for g in groups if sum((a - b) ** 2 for a, b in zip(g[0], colour)) < 600), None)
        if near:
            near[1] += weight
        else:
            groups.append([colour, weight])
    return ["#%02x%02x%02x" % tuple(g[0]) for g in sorted(groups, key=lambda g: -g[1])[:most]]


def _fonts(counts: dict[str, float]) -> list[str]:
    """The most used font by its usual name: Next.js calls Montserrat "__Montserrat_1f41d9"."""
    return [re.sub(r"^__(.+?)_[0-9a-f]{5,}$", r"\1", name).replace("_", " ") for name in _top(counts)]


def _top(counts: dict[str, float], most: int = 1) -> list[str]:
    return [k for k, _ in sorted(counts.items(), key=lambda item: -item[1])[:most]]


def summary(raw: dict) -> dict:
    """The measurements in the words the Planner and the Builder use."""
    dark = sum(_rgb(raw["root"])) < 240
    return {
        "colours": {"backgrounds": grouped(raw["back"], 5), "text": grouped(raw["text"], 3), "buttons": grouped(raw["button"], 3)},
        "fonts": {"headings": _fonts(raw["heads"]) or _fonts(raw["bodies"]), "body": _fonts(raw["bodies"]),
                  "heading_sizes_px": sorted(_top(raw["headSizes"], 4)), "body_size_px": _top(raw["bodySizes"])},
        "corners_px": _top(raw["radius"]), "shadows_on_cards": raw["cards"] > 0 and raw["shadows"] / raw["cards"] > .3,
        "dark": dark, "direction": raw["direction"], "language": raw["language"], "page_height_px": raw["height"],
        "signs_of_features": raw["signs"], "mostly_one_picture": raw["painted"]}


def _tiles(page, most: int, clock: Clock | None = None) -> list[bytes]:
    """At least one picture; no more once time runs low, because one picture of a heavy page can take 5 seconds."""
    size = page.viewport_size
    height = min(page.evaluate("() => document.documentElement.scrollHeight"), MAX_HEIGHT)
    tiles: list[bytes] = []
    for top in range(0, height, TILE)[:most]:
        if height - top <= 40 or tiles and clock and clock.left() < 10:
            break
        tiles.append(page.screenshot(full_page=True, animations="disabled", timeout=15000,
                                     clip={"x": 0, "y": top, "width": size["width"], "height": min(TILE, height - top)}))
    return tiles


def desktop(page, clock: Clock | None = None) -> tuple[dict, list[dict], list[bytes]]:
    """(measurements, sections, pictures) at desktop size."""
    page.evaluate(_SCROLL, MAX_HEIGHT)
    raw = page.evaluate(_MEASURE, MAX_HEIGHT)
    return summary(raw), raw["sections"], _tiles(page, MAX_TILES, clock)


def phone(page, uncover, clock: Clock) -> list[bytes]:
    """Pictures at phone size, in the same visit, so the site still knows the chosen city. Empty when it does not work."""
    from playwright.sync_api import Error
    from lib.capture.filter import LinkProblem
    from lib.capture.visit import parsed, settle
    if clock.left() < 25:
        return []
    try:
        page.set_viewport_size(PHONE)
        page.reload(wait_until="commit", timeout=clock.ms(12))
        parsed(page, clock)
        settle(page, Clock(min(5, clock.left())))
        uncover()
        page.evaluate(_SCROLL, TILE * MAX_PHONE_TILES)
        return _tiles(page, MAX_PHONE_TILES, clock)
    except (Error, LinkProblem):
        return []
