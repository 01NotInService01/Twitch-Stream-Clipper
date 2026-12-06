# Stream Clipper

Two Python scripts that find hype moments on live Twitch streams and turn them into vertical videos for short-form platforms.

- **`gta_clipper.py`** watches the chats of big English-language streams in a few categories (GTA VI, GTA V and Just Chatting by default). When chat suddenly speeds up, it asks Twitch to create a clip and saves the link to `clips.log`.
- **`process_clips.py`** reads `clips.log`, downloads each new clip and makes a 1080x1920 (9:16) video with a hook title, word-by-word captions and an optional punch-in zoom. It also writes a notes file with ready-to-paste captions and hashtags.

Nothing is uploaded automatically. You review the videos and post them yourself.

> Not affiliated with Twitch. Clips belong to the streamers: ask permission, credit them, and follow each platform's rules on reused content.

## Requirements

- Windows, macOS or Linux with Python 3.12 or newer (captions need a Python version that `faster-whisper` supports, such as 3.12)
- A Twitch developer application (free) and a user access token with the `clips:edit` scope
- Packages in `requirements.txt`

```
pip install -r requirements.txt
```

## Get a Twitch Client ID and token

1. Register an application at <https://dev.twitch.tv/console> (OAuth Redirect URL `http://localhost`, category Application Integration, client type Public). Copy the **Client ID**.
2. Open this link in a browser, replacing `YOUR_CLIENT_ID`, and authorize:

   ```
   https://id.twitch.tv/oauth2/authorize?client_id=YOUR_CLIENT_ID&redirect_uri=http://localhost&response_type=token&scope=clips:edit
   ```

3. The page will say it cannot be reached. Copy the value between `access_token=` and the next `&` from the address bar. Tokens expire after a few hours, so repeat this each session.

Keep your token private. Never commit it, post it, or put it in a screenshot.

## Usage

Run each script in its own terminal, in the same folder.

**Window 1: the clipper** (PowerShell syntax shown)

```
$env:TWITCH_CLIENT_ID="YOUR_CLIENT_ID"
$env:TWITCH_USER_TOKEN="YOUR_TOKEN"
python gta_clipper.py
```

On macOS or Linux use `export TWITCH_CLIENT_ID=...` and `export TWITCH_USER_TOKEN=...` instead.

**Window 2: the video maker**

```
python process_clips.py --captions
```

Finished videos appear in `clips_vertical/` as an `.mp4` plus a `.txt` notes file with the same name. The first run with `--captions` downloads a speech model (about 150 MB).

Keep both windows open while you want clips to be made.

## Settings

Set environment variables before starting a script, for example `$env:MIN_VIEWERS="500"`.

**gta_clipper.py**

| Variable | Meaning | Default |
|---|---|---|
| `GAME_NAME` | Categories to watch, comma separated | `Grand Theft Auto VI,Grand Theft Auto V,Just Chatting` |
| `ALWAYS_WATCH` | Streamers watched in those categories at any viewer count (`none` to disable) | a short built-in list |
| `MIN_VIEWERS` | Smallest stream to watch in the top lists | `1000` |
| `MAX_CHANNELS` | Top streams watched per category | `10` |
| `STREAM_LANGUAGE` | Stream language filter (`all` to disable) | `en` |
| `CLIP_DURATION` | Clip length in seconds (5 to 60) | `55` |
| `CLIP_DELAY` | Seconds to wait before clipping | `6` |
| `COOLDOWN` | Seconds between clips on one channel | `90` |
| `WARMUP` | Seconds to learn a chat before clipping it | `120` |
| `CONFIRM_SECS` | How long to wait for Twitch to finish a clip | `75` |

**process_clips.py**

| Option | Meaning | Default |
|---|---|---|
| `--captions` | Burn in word-by-word speech captions | off |
| `--no-hook` | Do not add the hook title | hook on |
| `HOOK_SECONDS` | Show the hook only for the first N seconds (0 = whole video) | `0` |
| `--no-zoom` / `ZOOM` | Turn off the punch-in zoom, or set its strength | `0.22` |
| `SFX_VOL` | Volume of the optional sound effect | `0.6` |
| `ANTHROPIC_API_KEY` | Optional: let Claude write the title ideas | unset |

Optional sound effects: create a folder named `sfx` next to the scripts and add your own recorded `.wav` or `.mp3` files. One is played at the zoom. Check the licence of any sound you use.

## How it works

1. The clipper joins the chat of each live stream anonymously and counts messages. A spike is a jump to several times the channel's normal speed with enough hype messages.
2. It calls the Twitch Create Clip API, waits until Twitch confirms the clip exists, and logs the link.
3. The video maker downloads the clip with `yt-dlp`, finds the loudest moment, builds the vertical layout with `ffmpeg`, adds the hook and captions, and writes the notes file.

## Troubleshooting

| Problem | Fix |
|---|---|
| `401 Unauthorized` | The token expired or was copied wrong. Get a new one. |
| `Category '...' not found` | The category does not exist on Twitch yet or the name differs. It keeps checking. |
| `clip failed: 403` | That streamer has clips disabled. The channel is skipped. |
| `captions skipped` | Check that `faster-whisper` is installed on a supported Python version. The video is still made without captions. |
| `emoji hook unavailable` | Install Pillow: `pip install pillow`. |
| `ffmpeg not found` | Install ffmpeg, or `pip install imageio-ffmpeg`. |
| Videos made twice | Only run one copy of `process_clips.py`. |

## Files created while running

`clips.log`, `processed.txt`, `hook_history.txt`, `clips_raw/`, `clips_vertical/` and `clip_context/` are created in the working folder. They are listed in `.gitignore` and should not be committed.

## Responsible use

Clips are public on Twitch under the account you authorize. Streamers own their content, and TikTok, YouTube and other platforms limit reach for unoriginal reposts. Add your own commentary, credit the streamer, avoid copyrighted music, and do not use bots or auto-posting tools.
