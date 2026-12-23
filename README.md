# Ultron

<img src="docs/island.png" alt="The island answering a question and offering a reminder" width="520">

A personal voice assistant that lives in a dynamic island at the top of your screen.
Say "Ultron", ask, and it answers. When there's an obvious next step, it has it ready.

## What works today

- **The island.** Opens when it hears its name, shows what it is doing, then gets out of the way.
- **Next steps.** After helping, it can offer one prepared follow-up. Say "yes" to take it.
  Turn the same kind down three times in a row and it stops offering it.
- **Messages.** "Tell Rahul I'm running late" drafts a WhatsApp message you can edit. After your
  yes it opens the chat with the text filled in; you press send. Email is sent directly after your yes.
- **Voice, all on your computer.** Wake word, speech to text, Voice ID and speech run locally.
  Say "learn my voice" and it answers only you. Interrupt it any time with "Ultron" or "stop";
  once it knows your voice, just talk over it.
- **Quick, honest replies.** It starts talking while the AI is still writing. If the AI claims it did
  something no tool did, you never hear the claim: it has to do it or admit it couldn't. Weather
  and news are looked up first, not guessed.
- **Tray menu.** Turn listening off (the microphone is really closed), pick the microphone and voice,
  and start with Windows. By voice: "stop listening".
- **Your screen (Windows).** "Move Chrome to the left", "put Word and Chrome side by side", "send this
  to the other monitor" and "minimize everything" are instant. For more, just ask: "drag the invoice
  into the Work folder", "turn on dark mode in Settings". It reads the window, does one step, and
  looks again before going on. **Press Esc twice, say "stop", or grab the mouse to take over.**
- **Table booking.** "Book a table for four at Olive Bistro on Saturday at 8." It fills in the form on
  known booking sites (OpenTable, Zomato, EazyDiner and others) and asks before the final button. If
  there is no such page, it offers to phone the place. Afterwards it offers a calendar entry.
- **Calls.** "Call Rahul" dials from your own phone. When someone calls, it says who; answer with
  "answer" or "decline". With a phone account it can also do the talking, or take messages.
- **Your day.** Google Calendar and unread Gmail.
- **Instant commands.** Time, timers, sound and opening apps or sites need no AI.
- **Everyday tools.** Reminders, memory, contacts, weather and web search.

## Set up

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
(`ollama pull qwen3.5:2b`).

**Calendar.** On a computer, open [Google Calendar](https://calendar.google.com) → Settings → your calendar
under "Settings for my calendars" → "Integrate calendar" → copy **Secret address in iCal format** into
`GOOGLE_CALENDAR_ICS`. Anyone with that link can read your calendar, so keep it private.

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

It always starts by saying it is an AI assistant taking notes. Each call it makes waits for your yes,
it can't agree to payments, and it never dials short or emergency numbers. If someone calls that
number and you don't react for 15 seconds, it answers and takes a message; ask "who called?" later.
To cover your mobile too, forward missed calls to it. Turn it off with "Help with my calls" in the tray.

## Run

```bash
cd shell && npm start
```

Say "Ultron", press **Ctrl+Shift+U** to talk without the name, or **Ctrl+Shift+Space** to type. The first start downloads
the speech models (about 600 MB); the island shows how far it is.

To try it in a browser without the desktop window, run this and open the link it prints:

```bash
uv run ultron --no-voice
```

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
| `ULTRON_VOICE=norman` | Male: `norman`, `john`, `bryce`. Female: `kristin`, `ljspeech` (American), `cori` (English), `alba` (Scottish) |
| `ULTRON_FX=1` | Metallic edge: `0` is a plain voice, `2` is heavy |
| `ULTRON_SPEED=1.0` | How fast it talks |

## If it can't use an app

Run this, click the app within 5 seconds, and it lists what Ultron can read there:

```bash
uv run --no-sync ultron --screen-test
```

A short or empty list means the app doesn't describe its controls (many games and drawing apps don't).
Apps running as administrator can't be controlled at all. Using apps takes a capable AI model;
set `ULTRON_PILOT_MODEL` to use a stronger one just for this.

## How it is built

| File | Job |
|---|---|
| `ultron/brain.py` | One request in, one answer out; cards that wait for your yes |
| `ultron/tools.py` | Everything it can do. Add a function with `@tool` to teach it more |
| `ultron/instant.py` | Commands that skip the AI |
| `ultron/voice.py` | Wake word, speech to text, Voice ID, speaking, interrupting |
| `ultron/models.py` | Downloads the speech models once and checks them |
| `ultron/screen.py` | Windows: moving windows, reading controls, mouse and keyboard |
| `ultron/pilot.py` | Using apps step by step, and the rules for what needs your yes |
| `ultron/day.py` | Calendar and mail |
| `ultron/booking.py` | Finding a booking page or phone number |
| `ultron/calls.py` | Your phone, Ultron's own calls, and noticing incoming ones |
| `ultron/sip.py` | The internet phone line |
| `ultron/server.py` | Local server and WebSocket |
| `ultron/web/island.html` | The island |
| `ultron/settings.py` | Tray menu choices |
| `shell/` | The transparent, always-on-top window (Electron) |

## Privacy and safety

- Audio stays on your computer. The text of a request goes to the AI model you chose.
- Messages, emails and new contacts always wait for your yes, enforced in code and not by the AI.
- On screen, sending, buying, deleting, installing and similar steps wait for your yes, each time. It
  recognises these by the names of buttons, so watch it with anything important. It never types
  passwords or card numbers, and stays out of terminals, password managers and banking windows.
- To use an app, the names of the controls and text in that window go to your AI model. No pictures are
  taken. The tray menu can turn this off.
- When Ultron talks on the phone, speech is turned to text on your computer; the text goes to your AI model
  and is saved in `~/.ultron/ultron.db`. No sound is recorded. Calls between you and the provider are not
  encrypted. Your name and number are given to restaurants you book.
- Calendar entries and the start of unread emails also go to your AI model when you ask about them.
- After a web search, an email or anything read on screen, anything that would change something also needs your yes, so a stranger's text
  can't make Ultron act.
- Your last 200 exchanges are kept in `~/.ultron/ultron.db`, so a restart doesn't lose the thread.
  Say "forget our conversation" to delete them.
- Questions about news, scores or prices go to a web search. Ones that mention you or your
  messages are never searched automatically.
- Keys, card numbers and one-time codes are hidden before text goes to a model.
- Until you say "learn my voice", anyone in the room can say "yes". After that, approving something
  by voice takes a full phrase like "yes, go ahead and do it", because a bare "yes" is too short to
  tell voices apart. Voice ID keeps honest people out; it is not a lock, and a recording could fool it.
- Talk that isn't for Ultron is checked for its name on your computer, then forgotten. What you say
  *to* it is written to `~/.ultron/ultron.log` so problems can be found.

## Credits

The idea and feature set were inspired by [OpenUltron](https://github.com/codeWithNitish01/OpenUltron)
and [OpenJarvis](https://github.com/open-jarvis/OpenJarvis). The code here is written from scratch.

Speech runs on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), with NVIDIA's Parakeet TDT 0.6B v3
(CC BY 4.0) for speech to text, Silero VAD,
[Piper](https://github.com/rhasspy/piper) voices trained on public-domain recordings
(the `alba` voice is by the University of Edinburgh, CC BY 4.0), and the
[WeSpeaker](https://github.com/wenet-e2e/wespeaker) VoxCeleb speaker model (CC BY 4.0).
