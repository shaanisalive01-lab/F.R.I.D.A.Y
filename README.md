# Ultron

<img src="docs/island.png" alt="The island answering a question and offering a reminder" width="520">

A personal voice assistant that lives in a dynamic island at the top of your screen.
Say "Ultron", ask, and it answers. When there's an obvious next step, it has it ready.

## What works today

- **The island.** Opens when it hears its name, moves with your voice, then gets out of the way. It shows the
  song that's playing and your timer; hover for the buttons. When both are on, one drops off as a bubble: click it to swap.
  Its orb is red while it listens and talks, gold while it thinks, a ring while it uses your screen (with the step and the time), and purple when it missed something.
- **Quick.** It works out your words while you pause, and how long it waits depends on them: "volume up" is answered after about half a second of silence,
  while "remind me to…" gets time. **Save a problem report** shows how long each part takes on your computer.
- **Next steps.** After helping, it can offer one prepared follow-up. Say "yes" to take it.
  Turn the same kind down three times in a row and it stops offering it.
- **Messages.** "Tell Rahul I'm running late" drafts a WhatsApp message you can edit. When you click
  Send it opens the chat in the WhatsApp app for Windows and presses send, but only once it has read your exact words
  in the message box. Without the app it opens WhatsApp Web and you press send. Email is sent directly after your click.
- **Memory.** It remembers what you tell it, and notices lasting things in what you say ("I study at night").
  See, add and delete all of it under **What Ultron knows about me** in the tray.
- **Voice, all on your computer.** Wake word, speech to text, Voice ID and speech run locally.
  Say "learn my voice" and it answers only you. Interrupt it any time with "Ultron" or "stop";
  or just start talking. If it doesn't understand "learn my voice", use **Teach Ultron my voice** in the tray.
  Three voices: Michael, George (British) and Heart.
- **Follow-ups.** For 7 seconds after an answer you can go on without the name. While a video, a TV or other people are talking, or right after
  it opened or played something, it wants its name again, unless it knows your voice. So say "learn my voice" once.
- **Sleep.** "Ultron, go to sleep" makes it keep quiet and hides the island completely, until you say "Ultron, wake up", press
  **Ctrl+Shift+U**, or untick **Asleep** in the tray. Reminders and timers still ring. The microphone stays on to hear you wake it;
  "stop listening" really closes it.
- **Risky actions need a click.** Sending, calling, deleting, closing an app and pressing buttons like "Pay" or "Send"
  wait for a click on the island. A spoken yes isn't enough, because a voice can be misheard or imitated.
- **Backup AI.** Save keys for several providers and choose their order in the **AI** tab. If one is busy, broken or too
  slow, the next one takes over, and an action that already ran is never run again.
- **Quick, honest replies.** It starts talking while the AI is still writing. If the AI claims it did
  something no tool did, you never hear the claim: it has to do it or admit it couldn't. Weather
  and news are looked up first, not guessed.
- **Tray menu.** Turn listening off (the microphone is really closed), pick the microphone and voice,
  and start with Windows. By voice: "stop listening".
- **Your screen (Windows).** "Move Chrome to the left", "put Word and Chrome side by side", "send this
  to the other monitor" and "minimize everything" are instant. For more, just ask: "drag the invoice
  into the Work folder", "turn on dark mode in Settings". It reads the window, does one step, and
  looks again before going on. **Press Esc twice, say "stop", or grab the mouse to take over.**
- **Point and click (Windows).** "Click Export", "press the Next button" and "where is the export button on my screen?" need no AI when
  the name is clear: the mouse goes there, and circles it if you only asked where. "This" means what your mouse is on, so
  "what does this button do?" works too. Words in apps that don't describe their buttons are read from how they look, on your computer.
- **A mind of its own.** It has opinions and tells you when it sees a better way, and you decide. Say "Ultron, think for yourself" (or
  tick **Let Ultron have its own ideas** in the tray) and now and then it looks at the window you are working in and tells you if
  it has a useful idea. Off until you ask for it. Whatever it wants to do waits for your yes.
- **Briefing.** "Good morning", "status report" or "what did I miss?": the time, weather, your calendar, reminders, unread mail, calls it took, and
  anything wrong with the computer. In the evening it tells you about tomorrow. Say once "my city is Pune" for the weather.
- **Check-up.** "Run a diagnostic" or "why is my laptop so slow?" looks at the processor, memory, disk, battery and internet, and says which app uses the most.
  It also warns you by itself, once a day at most, when the disk or memory is almost full.
- **Keeping watch.** "Tell me when the download is done", "tell me when Blender is finished", "tell me when this page changes" or "when it says on sale". It looks
  for up to a week, web pages every 5 minutes, and also tells your phone. Pages behind a sign-in don't work.
- **Protocols and names.** Every mode is also a protocol: "initiate study protocol". And "call me boss", if you like.
- **Table booking.** "Book a table for four at Olive Bistro on Saturday at 8." It fills in the form on
  known booking sites (OpenTable, Zomato, EazyDiner and others) and asks before the final button. If
  there is no such page, it offers to phone the place. Afterwards it offers a calendar entry.
- **Calls.** "Call Rahul" dials from your own phone. When someone calls, it says who; answer with
  "answer" or "decline". With a phone account it can also do the talking, or take messages.
- **What's on your screen (Windows).** "Explain this error", "summarize this page", "draft a reply to this
  message", "read this paragraph and sum it up": it reads the text in the window in front, or just what you selected.
  Scanned pages and apps like Google Docs are read by Windows' own text recognition, on your computer. For what a picture or video shows it asks before
  taking a picture of that one window, and tells you where the picture goes. That needs a Gemini (free), OpenAI or Claude key, or
  Ollama with a model that can see; without one it still reads the words in the picture.
- **Modes.** One phrase sets up your PC. See [Modes](#modes).
- **Your files.** Choose folders in the tray, then "what do my biology notes say about mitosis?" It
  answers and says which file, and page, it came from. Reads PDF, Word, PowerPoint, text, web pages and CSV.
- **Speaks up when useful.** A meeting in 15 minutes (and offers to open its link), a nearly empty battery,
  or a routine you usually start around now. Turn it off with "Speak up when useful" in the tray.
- **From your phone.** Ask, set reminders and approve things through your own Telegram bot.
- **Connected apps.** Notion, Linear and anything else with an MCP server.
- **Six languages.** English, Hindi, Spanish, French, German and Portuguese.
- **Your day.** Google Calendar and unread Gmail.
- **Any app.** It opens whatever the Start menu lists, Microsoft Store apps included, and says which names come closest if it can't find one.
- **Instant commands.** Time, timers, sound and opening apps or sites need no AI.
- **Everyday tools.** Reminders, memory, contacts, weather and web search.

<img src="docs/live.png" alt="The island showing the song that is playing, with a timer beside it" width="520">

## Install (Windows)

Download **[Ultron-Setup.exe](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Setup.exe)**
and open it. Windows may say "Windows protected your PC", because the app isn't signed with a paid certificate:
choose **More info → Run anyway**. Ultron then asks for an AI key; NVIDIA, OpenRouter and Gemini have free ones.

Ultron then has an icon on your desktop and opens when Windows starts. Untick **Start with Windows** in the tray to stop that.

Updates download by themselves. **Restart to update** in the tray installs one: a small window shows it working, and Ultron opens again when it is done.
The **Version** line in the tray shows which one you have and how the update is going; click it to look again.
Other settings go in the settings file, which **Open the settings file** in the tray opens.

## Install (Mac)

Download **[Ultron-Mac-arm64.dmg](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Mac-arm64.dmg)** for Macs with an
Apple chip (M1 and newer; Intel Macs aren't supported), open it and drag Ultron to Applications.
The app isn't signed with a paid certificate, so the first time macOS refuses to open it: go to **System Settings → Privacy & Security**, scroll down and choose
**Open Anyway**. Allow the microphone when it asks. Ultron sits in the menu bar. It can't update itself on a Mac: click **Version** in its menu to get the newest one.

## Install (Linux)

Download **[Ultron-Linux.AppImage](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Linux.AppImage)**, allow it to run
(Properties → Executable) and open it; it updates itself. On Ubuntu and Debian you can use
**[Ultron-Linux.deb](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Linux.deb)** instead. It needs a 64-bit Intel or AMD processor.
On GNOME the tray icon needs the AppIndicator extension. Playing and pausing music needs `playerctl`.

## What differs per system

| | Windows | Mac | Linux |
|---|---|---|---|
| Talking, the island, reminders, memory, files, calendar, mail, phone, connected apps | ✓ | ✓ | ✓ |
| Opening apps, volume, music keys, dark mode | ✓ | ✓ | ✓ |
| Closing apps by voice | ✓ | ✓ | – |
| Reading and using the screen, moving windows, song on the island | ✓ | – | – |
| Pressing send in WhatsApp, calls through Phone Link | ✓ | – | – |

## If something doesn't work

**If Ultron doesn't open,** a window says why; send a picture of it. What it said while starting is in `.ultron\start.log` in your user folder.

**Check Ultron** in the tray tries the microphone, speaker, AI keys, screen reading, WhatsApp, Phone Link and music. It says
what is working, not working or not installed, and how to fix it. It never sends a message or makes a call.

**Save a problem report** in the tray makes a text file that is safe to share: versions, switches, check results and errors, without
what you said, names, numbers, emails, file contents or keys. You read it before you save it. Don't share `ultron.log`
instead: that one holds what you said.

**Light mode** in the tray is for slower laptops. It uses smaller models and looks around less often. Measured on one computer
(two processor cores for the models):

| | Normal | Light |
|---|---|---|
| Memory for hearing and speaking | 1160 MB | 460 MB |
| Time to understand a short request | 0.6 s | 0.2 s |
| Time until the first sentence is ready | 1.2 s | 0.2 s |
| Words it gets wrong, clear recording | 2 to 3 in 100 | 3 to 4 in 100 |
| Words it gets wrong, echo and noise | 9 to 10 in 100 | 16 to 20 in 100 |

The voices in light mode are simpler: Norman and Kristin. The small listening model knows only English, so in other
languages light mode saves less. The first time, it downloads about 170 MB.

## Modes

**By clicking:** tray icon → **Modes → Add or change modes…**. Start from study, gaming or night mode, or make your own.

**By talking:** "When I say study mode, close Discord, open Notion on the left, set the volume to 20 and start a
25 minute timer." You see the steps and say yes once.

Then say "study mode", or pick it in the tray. A mode can open and close apps, open websites, place windows, set the volume,
switch Windows between dark and light, control music, and start timers and reminders. It can't send or buy anything.

## Run from the code

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js](https://nodejs.org) 22+.

```bash
uv sync --extra voice
```

```bash
cd shell && npm install
```

Create `~/.ultron/.env` (Windows: `C:\Users\<you>\.ultron\.env`) with one AI key:

```ini
# Free: NVIDIA_API_KEY, OPENROUTER_API_KEY or GEMINI_API_KEY
# Paid: OPENAI_API_KEY or ANTHROPIC_API_KEY
NVIDIA_API_KEY=

# Optional
ULTRON_MODEL=
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=
GOOGLE_CALENDAR_ICS=
```

Leave out lines you don't use. With no key, Ultron uses a local [Ollama](https://ollama.com) model
(`ollama pull qwen3.5:2b`). It is also the last backup when every provider fails. With `ULTRON_PROVIDER=ollama` nothing goes to a provider at all.

Then start it:

```bash
cd shell && npm start
```

The first start also puts an Ultron icon on your desktop (Windows) and opens it with Windows, so you need this only once.
Quit the installed Ultron first if you have both; only one can run at a time.

Say "Ultron", press **Ctrl+Shift+U** to talk without the name, or **Ctrl+Shift+Space** to type. The first start downloads
the speech models (about 900 MB); the island shows how far it is.

To try it in a browser without the desktop window, run this and open the link it prints:

```bash
uv run ultron --no-voice
```

**Calendar.** Choose **Connect my calendar…** in the tray and paste your Google calendar's secret address; the window shows where
to find it. Anyone with that address can read your calendar, so keep it private. (In the settings file it is `GOOGLE_CALENDAR_ICS`.)

**Gmail.** Turn on 2-Step Verification, then make an [app password](https://myaccount.google.com/apppasswords)
for `GMAIL_APP_PASSWORD`. Your normal password won't work.

**Bookings.** Tell it once: "My name is Asha and my number is +91 98765 43210."

## Calls

**From your own phone (free, Windows).** Open the **Phone Link** app, connect your phone and turn on
**Calls**. Ultron dials through it, and you talk using your computer's microphone. It also notices
calls ringing in Phone Link and the WhatsApp app.

**Ultron does the talking (optional, paid).** It needs an account with an internet phone provider that
offers plain SIP over UDP, such as Zadarma, Telnyx or Twilio. Prices and rules differ by country, and
some countries restrict internet calls, so check first. Then add:

```ini
ULTRON_SIP_SERVER=sip.example.com
ULTRON_SIP_USER=
ULTRON_SIP_PASSWORD=
# the number people see, if your provider needs it
ULTRON_SIP_NUMBER=
```

It always starts by saying it is an AI assistant taking notes. Each call it makes waits for your click,
it can't agree to payments, and it never dials short or emergency numbers. If someone calls that
number and you don't react for 15 seconds, it answers and takes a message; ask "who called?" later.
To cover your mobile too, forward missed calls to it. Turn it off with "Help with my calls" in the tray.

## Your phone

1. In Telegram, message **@BotFather**, send `/newbot` and follow the steps. It gives you a token.
2. Add `TELEGRAM_BOT_TOKEN=` with that token to `~/.ultron/.env` and start Ultron again.
3. In the tray choose **Connect my phone**, and send the code it shows to your bot.

Only that one chat is ever answered. Your computer has to be on and awake. Reminders arrive on both. Things
you need to be at the computer for, such as using the screen, calling from your phone or booking a table, don't work from there.

## Connected apps

For Notion, choose **Connected apps → Connect Notion** in the tray, or say "connect Linear", and sign in in the browser.
For others, choose **Edit the list** and add the app's MCP server, in the format other assistants use:

```json
{
  "mcpServers": {
    "files": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\you\\Notes"] },
    "example": { "url": "https://mcp.example.com/mcp", "headers": { "Authorization": "Bearer YOUR_KEY" } }
  }
}
```

Changes work at once. Only add servers you trust: they run on your computer. Some companies, Slack and Spotify among
them, make you register your own app with them first, or have no official server; check their documentation.

## Languages

Choose one under **Language** in the tray. In other languages than English the natural voices speak. Hindi also needs a larger
speech model (about 560 MB, and roughly 1.5 GB more memory), and takes a few seconds longer to understand you.
You still call it "Ultron". Buttons, and commands that skip the AI, stay in English, and so do phone calls.

## If it doesn't hear you

Press **Ctrl+Shift+U** and talk: that skips the wake word. If it misses its name often, type
"learn my voice"; it also learns how you say "Ultron". The top line of the tray menu shows the state of the voice.

This checks every part of voice, says which one fails, and saves the result to `~/.ultron/voice-check.txt`:

```bash
uv run --no-sync ultron --mic-test
```

Settings for `~/.ultron/.env`, all optional. The tray menu wins over these for microphone and voice:

| Setting | What it does |
|---|---|
| `ULTRON_MIC=headset` | Use the microphone whose name contains this |
| `ULTRON_VOICE=michael` | `michael`, `george` (British) or `heart`. In other languages `atlas` or `maya` |
| `ULTRON_FX=1` | Adds a metallic edge; `2` is heavy. No voice has one unless you set this |
| `ULTRON_SPEED=1.0` | How fast it talks |

## If links open in a small window in Zen

That is Zen's own "Little Zen". Turn off opening links from other apps in it in Zen's settings, under **Links**.

## If it can't use an app

Run this, click the app within 5 seconds, and it lists what Ultron can read there:

```bash
uv run --no-sync ultron --screen-test
```

A short or empty list means the app doesn't describe its controls (many games and drawing apps don't). Ultron then reads the words
in a picture of the window, which stays on your computer, and can click those. Buttons with only a picture on them stay hidden to it.
Apps running as administrator can't be controlled at all. Using apps takes a capable AI model;
set `ULTRON_PILOT_MODEL` to use a stronger one just for this.

## How it is built

| File | Job |
|---|---|
| `ultron/brain.py` | One request in, one answer out; cards that wait for your yes |
| `ultron/tools.py` | Everything it can do. Add a function with `@tool` to teach it more |
| `ultron/instant.py` | Commands that skip the AI |
| `ultron/voice.py` | Joins hearing and speaking to the rest |
| `ultron/listening.py` | Microphone, wake word, speech to text, and noticing that you talk over it |
| `ultron/speaking.py` | Turning answers into sound |
| `ultron/stopwatch.py` | How long you wait, and for what |
| `ultron/spoken.py` | Where sentences end, and how numbers and signs are said |
| `ultron/voiceid.py` | Knowing your voice |
| `ultron/echo.py` | Taking its own voice out of the microphone, so you can talk over it |
| `ultron/models.py` | Downloads the speech models once and checks them |
| `ultron/screen.py` | Windows: moving windows, reading controls, mouse and keyboard |
| `ultron/pilot.py` | Using apps step by step, and the rules for what needs your yes |
| `ultron/look.py` | Questions about the screen, and the clipboard |
| `ultron/routines.py` | Modes: one phrase, several steps |
| `ultron/memory.py` | What it knows about you, and what it may pick up |
| `ultron/whatsapp.py` | Pressing send in the WhatsApp app |
| `ultron/playing.py` | Music and charging for the island |
| `ultron/files.py` | The index of your documents |
| `ultron/notice.py` | Speaking up by itself |
| `ultron/status.py` | The briefing, the check-up of the computer and early warnings |
| `ultron/lookout.py` | Keeping watch on a program, a download or a web page |
| `ultron/ideas.py` | Its own ideas, its principles, and what it may never offer |
| `ultron/telegram.py` | Your phone |
| `ultron/apps.py` | Connected apps (MCP) |
| `ultron/languages.py` | What each language needs |
| `ultron/day.py` | Calendar and mail |
| `ultron/booking.py` | Finding a booking page or phone number |
| `ultron/calls.py` | Your phone, Ultron's own calls, and noticing incoming ones |
| `ultron/sip.py` | The internet phone line |
| `ultron/llm.py` | Talking to your AI providers, and going on to the next one |
| `ultron/checks.py` | Check Ultron |
| `ultron/report.py` | The problem report |
| `ultron/server.py` | Local server and WebSocket |
| `ultron/web/island.html` | The island |
| `ultron/web/home.html` | The window for modes, memory and your AI key |
| `ultron/settings.py` | Tray menu choices |
| `shell/` | The transparent, always-on-top window (Electron) |
| `shell/bundle.py` | Packs Python and the backend for the installer |

**A new version.** Set the same version in `shell/package.json` and `pyproject.toml`, run `uv lock`, commit, then
[publish a release](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/new) with a new tag such as `v1.0.6`. GitHub tests it, builds the installer and publishes it, and every installed Ultron updates itself.
To build one yourself, in `shell`: `npm run bundle && npm run dist`, on the system it is for. Pushing to a `claude/` branch tests and packs it for all three systems without publishing.

## Privacy and safety

- Audio stays on your computer. The text of a request goes to the AI model you chose, and to your next provider if that one fails.
- Messages, emails and calls always wait for your click, enforced in code and not by the AI.
- On screen, sending, buying, deleting, installing and similar steps wait for your click, each time. It
  recognises these by the names of buttons, so watch it with anything important. It never types
  passwords or card numbers, and stays out of terminals, password managers and banking windows.
- To use an app, the names of the controls and text in that window go to your AI model. The tray menu can turn this off.
- With "its own ideas" on, the text of the window in front goes to your AI model at most every 15 minutes, and only when you stay in it and
  its text changed. Chats, mail, banking, sign-in and private browsing windows are skipped, by the app and the window's title. It can't offer to
  message, call, buy or delete.
- When an app doesn't describe its controls, a picture of its window is read on your computer and thrown away. Only the words go to your AI model.
- A picture of a window is sent anywhere only after your click, and only of the window named on the card. If you saved a key for Gemini, OpenAI or
  Claude it goes to the first of them; otherwise a local Ollama model looks at it and it stays on your computer.
  `ULTRON_VISION_MODEL` picks another model from your provider.
- The index of your files stays in `~/.ultron/files.db`. Only the few passages that match a question go to your AI model.
  Files with names like "passwords" are skipped, and so are ones that exist only in the cloud.
- What you send through Telegram passes through Telegram's servers, like any bot chat.
- Connected apps get what you ask them to do. Anything an app doesn't mark as read-only waits for your click, each time.
  Sign-ins are kept in `~/.ultron/apps`.
- When Ultron talks on the phone, speech is turned to text on your computer; the text goes to your AI model
  and is saved in `~/.ultron/ultron.db`. No sound is recorded. Calls between you and the provider are not
  encrypted. Your name and number are given to restaurants you book.
- The briefing and the check-up are made on your computer, without the AI. A page it watches is read straight from the website; its words are never spoken or sent to the AI.
- Calendar entries and the start of unread emails also go to your AI model when you ask about them.
- After a web search, an email, a file, a connected app or anything read on screen, anything that would change something also needs your click, so a stranger's text
  can't make Ultron act.
- What it learns about you stays in `~/.ultron/ultron.db`; the facts are sent to your AI model along with requests. After a chat,
  your own words from it are sent there once more to look for lasting facts. It never learns from web pages, emails, files or the
  screen, or from a voice it knows isn't yours. It is told to leave out health, money, religion, politics and secrets, and the code
  checks for them too, but look through the list now and then. **Notice things about me** switches it off.
- Your last 200 exchanges are kept in `~/.ultron/ultron.db`, so a restart doesn't lose the thread.
  Say "forget our conversation" to delete them.
- Questions about news, scores or prices go to a web search. Ones that mention you or your
  messages are never searched automatically.
- Keys, card numbers and one-time codes are hidden before text goes to a model.
- Until you say "learn my voice", anyone in the room can ask it things; risky actions still need your click. Voice ID keeps honest
  people out; it is not a lock, and a recording could fool it. Tried on recordings of 38 people reading aloud, with the echo and
  noise of a desk added, it turned the right person away 6 times in 100 and let a stranger in 3 times in 1000. From
  across the room it turned the right person away about 1 time in 4. Real rooms and microphones will differ.
- Talk that isn't for Ultron is checked for its name on your computer, then forgotten. What you say
  *to* it is written to `~/.ultron/ultron.log` on your computer so problems can be found. The problem report never copies from it.

## Credits

The idea and feature set were inspired by [OpenUltron](https://github.com/codeWithNitish01/OpenUltron)
and [OpenJarvis](https://github.com/open-jarvis/OpenJarvis). The code here is written from scratch.

Speech runs on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), with NVIDIA's Parakeet TDT 0.6B v3
and, in light mode, Parakeet TDT-CTC 110M (both CC BY 4.0) for speech to text, Silero VAD, the most human voices of [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0), the natural voices of
[Supertonic 3](https://github.com/supertone-inc/supertonic) (OpenRAIL-M: its licence lists uses that aren't allowed, such as impersonating people),
[Piper](https://github.com/rhasspy/piper) voices trained on public-domain recordings
(`siwis` is from the SIWIS corpus, CC BY 4.0), and the
ResNet34 speaker model from [WeSpeaker](https://github.com/wenet-e2e/wespeaker), trained on VoxCeleb (CC BY 4.0).
Voice ID was tuned on [LibriSpeech](https://www.openslr.org/12) (CC BY 4.0).
Hindi uses OpenAI's Whisper large-v3-turbo (MIT). Its two voices, `pratham` and `priyamvada`, are CC BY-NC-SA 4.0:
fine for personal use, not for anything commercial.
