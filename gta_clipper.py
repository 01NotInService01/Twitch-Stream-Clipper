"""
Twitch auto-clipper: watches chat in live streams of a game category,
detects hype spikes, and creates Twitch clips automatically.

Setup:
  pip install requests
  export TWITCH_CLIENT_ID=...        # from dev.twitch.tv/console
  export TWITCH_USER_TOKEN=...       # user token with the clips:edit scope
  python gta_clipper.py

Get a user token with the Twitch CLI:  twitch token -u -s clips:edit
"""
import os, re, json, socket, threading, time, collections
import requests

CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
TOKEN = os.environ["TWITCH_USER_TOKEN"]

# Categories to watch, comma separated (exact Twitch category names).
# Change with  $env:GAME_NAME="Grand Theft Auto VI,Grand Theft Auto V,Just Chatting,Minecraft"  (default: GTA VI, GTA V and Just Chatting)
GAME_NAMES = [g.strip() for g in os.getenv("GAME_NAME", "Grand Theft Auto VI,Grand Theft Auto V,Just Chatting").split(",") if g.strip()]
# Only big streams: watch the most-viewed streams that have at least MIN_VIEWERS watching.
# Change with  $env:MIN_VIEWERS="3000"  /  $env:MAX_CHANNELS="20"
MAX_CHANNELS = int(os.getenv("MAX_CHANNELS", "10"))   # top streams to watch PER category
MIN_VIEWERS = int(os.getenv("MIN_VIEWERS", "1000"))   # ignore streams smaller than this

# Streamers to watch (Twitch login names). They are only watched while live in one of the categories above.
# Override with:  $env:CHANNELS="name1,name2"   or watch the whole category with  $env:CHANNELS="all"
_raw = os.getenv("CHANNELS", "all")
CHANNELS = [] if _raw.strip().lower() == "all" else [c.strip().lower() for c in _raw.split(",") if c.strip()]
REFRESH_SECS = 120       # how often to re-check who is live

WINDOW = 10              # seconds that count as "right now"
BASELINE_WINDOW = 120    # seconds used to measure normal chat speed
SPIKE_MULT = 3.0         # recent rate must be this many times baseline
MIN_MSGS = 15            # and at least this many messages in WINDOW
MIN_HYPE_RATIO = 0.15    # share of recent messages that look like hype
WARMUP = int(os.getenv("WARMUP", "120"))           # seconds to learn a chat's normal speed before clipping it
CONFIRM_SECS = int(os.getenv("CONFIRM_SECS", "75"))  # how long to wait for Twitch to finish making a clip
COOLDOWN = int(os.getenv("COOLDOWN", "90"))           # seconds between clips on the same channel
CLIP_DELAY = int(os.getenv("CLIP_DELAY", "6"))           # wait a bit so the clip includes the reaction
CLIP_DURATION = int(os.getenv("CLIP_DURATION", "55"))       # seconds (5-60)

HYPE = re.compile(
    r"lmao|lmfao|omg|clip|pog|\bLUL\b|KEKW|OMEGALUL|\bwtf\b|no way|bruh|\?\?\?|!!!",
    re.I,
)

# Only watch streams whose broadcast language is set to this (Twitch language code).
# "en" = English only. Use  $env:STREAM_LANGUAGE="all"  to turn the filter off.
_lang = os.getenv("STREAM_LANGUAGE", "en").strip().lower()
LANGUAGE = None if _lang == "all" else _lang

# Streamers that are ALWAYS watched while live, whatever category they are in.
# Change with  $env:ALWAYS_WATCH="name1,name2"   or turn off with  $env:ALWAYS_WATCH="none"
_aw = os.getenv("ALWAYS_WATCH",
                "kaicenat,ishowspeed,xqc,ludwig,timthetatman,summit1g,sodapoppin,shroud,caseoh_,caseoh247,ohnepixel,elanip")
ALWAYS_WATCH = [] if _aw.strip().lower() == "none" else [c.strip().lower() for c in _aw.split(",") if c.strip()]

API = "https://api.twitch.tv/helix"
HEADERS = {"Client-Id": CLIENT_ID, "Authorization": f"Bearer {TOKEN}"}

msgs = collections.defaultdict(collections.deque)   # channel -> deque[(ts, is_hype)]
last_clip = collections.defaultdict(float)
first_msg = {}                                      # channel -> when we first saw its chat
not_clippable = set()                               # channels that have clips disabled
channel_game = {}                                   # login -> category name
channel_title = {}                                  # login -> stream title
channel_viewers = {}                                # login -> viewer count

STOP = set("""the a an and or but is are was were be to of in on it its this that for with at as i you he she
we they me my your his her our their so if not no yes do did does just have has had from by can will would
what when how why who too very really like get got one all out up im dont its thats""".split())
channel_ids = {}                                    # login -> broadcaster id
lock = threading.Lock()


def api_get(path, **params):
    """GET from the Twitch API. Retries a few times on network hiccups (SSL/connection errors, 5xx, 429)."""
    last = None
    for attempt in range(4):
        try:
            r = requests.get(f"{API}{path}", headers=HEADERS, params=params, timeout=15)
            r.raise_for_status()
            return r.json()["data"]
        except requests.exceptions.HTTPError as e:
            code = e.response.status_code if e.response is not None else 0
            if code < 500 and code != 429:
                raise                      # 401/403/404 etc: retrying will not help
            last = e
        except requests.exceptions.RequestException as e:
            last = e                       # connection reset, SSL EOF, timeout...
        time.sleep(2 * (attempt + 1))
    raise last


_warned = set()


def find_game_ids():
    """Look up every category in GAME_NAMES. Categories that don't exist yet are skipped."""
    ids = []
    for name in GAME_NAMES:
        cats = api_get("/search/categories", query=name, first=10)
        match = [g["id"] for g in cats if g["name"].lower() == name.lower()]
        if match:
            ids.append(match[0])
            _warned.discard(name)
        elif name not in _warned:
            _warned.add(name)
            print(f"Category '{name}' not found (yet) - will keep checking. "
                  f"Closest: {[g['name'] for g in cats[:4]]}")
    return ids


def top_streams(game_ids):
    """Biggest English streams (MIN_VIEWERS+) from each category, MAX_CHANNELS per category."""
    extra = {"language": LANGUAGE} if LANGUAGE else {}
    out = []
    for gid in game_ids:
        if CHANNELS:
            data = api_get("/streams", game_id=gid, user_login=CHANNELS, first=100, **extra)
        else:
            data = api_get("/streams", game_id=gid, first=100, **extra)   # sorted by viewers
        data = [s for s in data if s["viewer_count"] >= MIN_VIEWERS]
        data.sort(key=lambda s: s["viewer_count"], reverse=True)
        out += data[:MAX_CHANNELS]
    if ALWAYS_WATCH:                              # big names, any category, any viewer count
        seen = {x["user_login"] for x in out}
        for st in api_get("/streams", user_login=ALWAYS_WATCH, game_id=game_ids, first=100, **extra):   # only while in these categories
            if st["user_login"] not in seen:
                out.append(st)
    return out


def build_context(login, recent):
    """Summarise what chat was saying during the spike (used later to write better captions)."""
    words = collections.Counter()
    for m in recent:
        for w in re.findall(r"[A-Za-z0-9!?']+", m[2]):
            wl = w.lower()
            if len(wl) >= 1 and wl not in STOP:
                words[wl] += 1
    top = [w for w, c in words.most_common(12) if c >= 2][:10]
    samples = [m[2] for m in recent if m[1]][:5] or [m[2] for m in recent][:5]
    return {
        "channel": login,
        "game": channel_game.get(login, ""),
        "stream_title": channel_title.get(login, ""),
        "viewers": channel_viewers.get(login, 0),
        "msgs_in_window": len(recent),
        "top_words": top,
        "sample_messages": [t[:120] for t in samples],
    }


def create_clip(login, ctx=None):
    time.sleep(CLIP_DELAY)
    bid = channel_ids[login]
    r = requests.post(f"{API}/clips", headers=HEADERS,
                      params={"broadcaster_id": bid, "duration": CLIP_DURATION}, timeout=15)
    if r.status_code not in (200, 202):
        print(f"[{login}] clip failed: {r.status_code} {r.text}")
        if r.status_code == 403:
            not_clippable.add(login)
            print(f"[{login}] clips are disabled there - skipping this channel from now on")
        return
    clip = r.json()["data"][0]
    # Twitch can hand back a clip ID for a clip that never actually gets created.
    # Only keep it once Get Clips confirms it exists (give it up to CONFIRM_SECS seconds).
    url = None
    waited = 0
    while waited < CONFIRM_SECS:
        time.sleep(3)
        waited += 3
        try:
            found = api_get("/clips", id=clip["id"])
        except Exception:
            found = []
        if found:
            url = found[0]["url"]
            break
    if not url:
        print(f"[{login}] Twitch never finished the clip after {CONFIRM_SECS}s - skipped")
        return
    print(f"[{login}] CLIP CREATED (ready after {waited}s) -> {url}")
    try:
        os.makedirs("clip_context", exist_ok=True)
        with open(os.path.join("clip_context", f"{clip['id']}.json"), "w", encoding="utf-8") as cf:
            json.dump({**(ctx or {}), "clip_id": clip["id"], "url": url}, cf, ensure_ascii=False, indent=1)
    except Exception as e:
        print("could not save clip context:", e)
    with open("clips.log", "a") as f:
        f.write(f"{time.strftime('%F %T')}\t{login}\t{url}\t{channel_game.get(login, '')}\n")


def check_spike(login, now):
    if login in not_clippable:
        return
    first_msg.setdefault(login, now)
    if now - first_msg[login] < WARMUP:
        return                          # baseline not learned yet: "spikes" here are usually false alarms
    q = msgs[login]
    while q and now - q[0][0] > BASELINE_WINDOW:
        q.popleft()
    recent = [m for m in q if now - m[0] <= WINDOW]
    older = len(q) - len(recent)
    if len(recent) < MIN_MSGS:
        return
    baseline_per_window = older / max(1, (BASELINE_WINDOW - WINDOW) / WINDOW)
    hype_ratio = sum(1 for m in recent if m[1]) / len(recent)
    if (len(recent) >= SPIKE_MULT * max(baseline_per_window, 1)
            and hype_ratio >= MIN_HYPE_RATIO
            and now - last_clip[login] > COOLDOWN):
        last_clip[login] = now
        print(f"[{login}] spike: {len(recent)} msgs/{WINDOW}s "
              f"(baseline {baseline_per_window:.1f}), hype {hype_ratio:.0%}")
        threading.Thread(target=create_clip, args=(login, build_context(login, recent)), daemon=True).start()


class Chat:
    def __init__(self):
        self.sock = None
        self.joined = set()

    def send(self, line):
        with lock:
            self.sock.sendall((line + "\r\n").encode())

    def connect(self):
        self.sock = socket.create_connection(("irc.chat.twitch.tv", 6667))
        self.send("PASS SCHMOOPIIE")          # anonymous read-only login
        self.send("NICK justinfan48213")
        self.joined = set()

    def sync(self, wanted):
        for ch in wanted - self.joined:
            self.send(f"JOIN #{ch}")
            time.sleep(0.6)                   # stay under join rate limit
        for ch in self.joined - wanted:
            self.send(f"PART #{ch}")
        self.joined = set(wanted)

    def listen(self):
        buf = ""
        while True:
            data = self.sock.recv(4096).decode("utf-8", "ignore")
            if not data:
                raise ConnectionError("IRC closed")
            buf += data
            *lines, buf = buf.split("\r\n")
            for line in lines:
                if line.startswith("PING"):
                    self.send("PONG :tmi.twitch.tv")
                elif " PRIVMSG #" in line:
                    try:
                        head, text = line.split(" PRIVMSG #", 1)[1].split(" :", 1)
                    except ValueError:
                        continue
                    now = time.time()
                    msgs[head].append((now, bool(HYPE.search(text)), text))
                    check_spike(head, now)


def refresher(chat):
    while True:
        wait = REFRESH_SECS
        try:
            game_ids = find_game_ids()          # re-checked every cycle so GTA VI is picked up once it exists
            if not game_ids:
                print("None of the categories exist yet - checking again soon.")
            else:
                streams = top_streams(game_ids)
                for s in streams:
                    channel_ids[s["user_login"]] = s["user_id"]
                    channel_game[s["user_login"]] = s["game_name"]
                    channel_title[s["user_login"]] = s.get("title", "")
                    channel_viewers[s["user_login"]] = s.get("viewer_count", 0)
                wanted = {s["user_login"] for s in streams}
                chat.sync(wanted)
                shown = ", ".join(f"{s['user_login']} ({s['viewer_count']:,}, {s['game_name']})"
                                  for s in streams)
                print(f"Watching {len(wanted)} channels [{LANGUAGE or 'any language'}, "
                      f"{MIN_VIEWERS:,}+ viewers]: {shown or '(none live yet)'}")
        except Exception as e:
            print("refresh error (will retry in 20s):", e)
            wait = 20
        time.sleep(wait)


def main():
    while True:
        chat = Chat()
        try:
            chat.connect()
            threading.Thread(target=refresher, args=(chat,), daemon=True).start()
            chat.listen()
        except Exception as e:
            print("connection lost, retrying in 5s:", e)
            time.sleep(5)


if __name__ == "__main__":
    main()
