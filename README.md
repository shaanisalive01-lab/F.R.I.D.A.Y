# F.R.I.D.A.Y.

<img src="docs/island.png" alt="The island answering a question and offering a reminder" width="520">

Friday is a personal voice assistant that lives in a dynamic island at the top of your screen.
Say "Friday", ask, and it answers. When there's an obvious next step, it has it ready.

## What works today

- **The island.** Opens when it hears its name, shows what it is doing, then gets out of the way.
- **Next steps.** After helping, it can offer one prepared follow-up. Say "yes" to take it.
  Turn the same kind down three times in a row and it stops offering it.
- **Messages.** "Tell Rahul I'm running late" drafts a WhatsApp message you can edit. After your
  yes it opens the chat with the text filled in; you press send. Email is sent directly after your yes.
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

Create `~/.friday/.env` (Windows: `C:\Users\<you>\.friday\.env`) with one AI key:

```ini
# Free: NVIDIA_API_KEY, OPENROUTER_API_KEY or GEMINI_API_KEY
# Paid: OPENAI_API_KEY or ANTHROPIC_API_KEY
NVIDIA_API_KEY=

# Optional
FRIDAY_MODEL=
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=
```

Leave out lines you don't use. With no key, Friday uses a local [Ollama](https://ollama.com) model
(`ollama pull qwen3.5:2b`).

## Run

```bash
cd shell && npm start
```

Say "Friday" or "Hey Friday", or press **Ctrl+Shift+Space** to type. It answers to its name, not the day:
"see you on Friday" won't wake it. The first start downloads the speech models.

To try it in a browser without the desktop window, run this and open the link it prints:

```bash
uv run friday --no-voice
```

## How it is built

| File | Job |
|---|---|
| `friday/brain.py` | One request in, one answer out; cards that wait for your yes |
| `friday/tools.py` | Everything it can do. Add a function with `@tool` to teach it more |
| `friday/instant.py` | Commands that skip the AI |
| `friday/voice.py` | Wake word, speech to text, speaking |
| `friday/server.py` | Local server and WebSocket |
| `friday/web/island.html` | The island |
| `shell/` | The transparent, always-on-top window (Electron) |

## Privacy and safety

- Audio stays on your computer. The text of a request goes to the AI model you chose.
- Messages, emails and new contacts always wait for your yes, enforced in code and not by the AI.
- After a web search, anything that would change something also needs your yes, so a web page
  can't make Friday act.
- Keys, card numbers and one-time codes are hidden before text goes to a model.
- It does not recognise *whose* voice it hears yet, so anyone in the room can say "yes".

## Next

- [ ] Booking a table online
- [ ] Phone calls: making them, then taking them
- [ ] Voice ID, so it only answers you
- [ ] Driving apps on screen
- [ ] Interrupting it while it talks

## Credits

The idea and feature set were inspired by [OpenUltron](https://github.com/codeWithNitish01/OpenUltron)
and [OpenJarvis](https://github.com/open-jarvis/OpenJarvis). The code here is written from scratch.
