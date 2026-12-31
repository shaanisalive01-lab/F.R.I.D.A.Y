# Ultron

<img src="docs/island.png" alt="The island answering a question and offering a reminder" width="520">

A personal voice assistant that lives in a dynamic island at the top of your screen, for Windows, Mac and Linux.
Say "Ultron", ask, and it answers. It takes after JARVIS and FRIDAY: it briefs you, keeps watch, uses your apps, and asks before anything risky.

**Install:** [Windows](#install-windows) · [Mac](#install-mac) · [Linux](#install-linux) · [What differs per system](#what-differs-per-system)

## Try these first

| Say | What happens |
|---|---|
| "Good morning" | Time, weather, calendar, reminders, unread mail, and anything wrong with your computer |
| "Tell Rahul I'm running late" | Drafts a WhatsApp message; you click Send |
| "Tell me when the download is done" | Keeps watch, and tells you |
| "Where is the export button on my screen?" | Moves the mouse there and circles it (Windows, Linux with X11) |
| "Summarize this page" | Reads the window in front of you (Windows and Linux) |
| "Split screen with Zen and Claude" | Half the screen each, and opens them if they are closed (Windows, Linux with X11) |
| "Study mode" | Sets up your apps, sound and timer in one go, once you've [made the mode](#modes) |
| "Learn my voice" | From then on it answers only you, and the friends whose voice you teach it |

## What it can do

### Talking with it

- **The island** opens when it hears its name and then gets out of the way. It shows your timer and, on Windows and Linux, the song that's playing;
  hover for the buttons. When both are on, one drops off as a bubble: click it to swap.
- **The orb** in it is red while Ultron listens and talks, gold while it thinks, a ring while it uses your screen, and purple when it missed something.
- **Looks and shapes.** The island can be red, blue or clean: "use the blue look", or click through them under **How the island looks** in the tray. It changes shape with what it does: your words above the answer, a light over the lines while it reads,
  a sight when it points at something, your day in rows for the briefing, and a bell when it needs your attention. "Turn off the beeps" silences its quiet sounds.
<img src="docs/looks.png" alt="The island in red with a conversation, in blue with a briefing, and in clean with an alert" width="820">

- **Your voice stays on your computer.** Wake word, speech to text, Voice ID and speech all run locally. It speaks as Michael, George (British) or Heart.
- **It answers soon, but lets you finish.** It works out your words while you pause: "volume up" is acted on after about half a second, while
  "remind me to…" gets time. It also hears from your tone whether a sentence is over (not in light mode).
- **Family and friends.** "Learn Rahul's voice", and Rahul reads five sentences. From then on Ultron knows them by name, for up to 5 people. Guests can ask for the weather, look things up, set timers, and do music and lights.
  Your messages, calendar, files, memory and screen stay yours, and guests can't answer a question that is meant for you. "Who am I?", "whose voices do you know?", "forget Rahul's voice". Learn your own voice first.
- **A fast voice.** "Use the fast voice", or tick it in the tray: a simpler voice that a slow laptop makes about ten times as fast. "Use the good voice" brings the other one back. Ultron says so once when its voice is what keeps you waiting.
- **Put it right.** While Ultron thinks, works or talks, just say "no, I meant Chrome", "wait" or "stop". No name needed.
- **Plain things.** "Close everything", "close all tabs in all windows", "close 3 tabs", "lock my laptop", "restart my laptop" (asks first), "brightness to 50", "take a screenshot", "press space", "open Zen and Spotify". All without AI.
- **It plans first.** "Write hello world in this document and save it", "rename notes.txt to ideas.txt", "make a new folder called Holiday": Ultron works out all the steps at once, does them, checks each button at the moment it needs it, and remembers the way that worked (never what was typed). Sending, paying, deleting and installing still wait for your yes, also in the middle of a plan.
- **Full access to your screen.** Say "you always have access to my screen" and click once. With every question Ultron then also reads the window in front, and its text goes to your AI; it does longer tasks and asks less. Never banking, passwords or terminals. "Stop watching my screen" ends it.
- **A real problem report.** "Make a problem report" puts what Ultron's own code noted on your clipboard, without anything you said.
- **Without its name.** Say "you don't need your name", or tick it in the tray: volume, music, timers, dark mode and opening apps then work without "Ultron", in your voice only. Everything else still needs the name. Off by default.
- **The doorbell.** "Learn my doorbell", then ring it once. From then on Ultron says when somebody is at the door, on your phone too: handy with headphones on. It has to hear the bell through your microphone, so it works while the microphone is on.
- **Interrupt it** with "Ultron", "stop", or by just talking.
- **In writing.** "Don't speak, just give it to me in writing" shows that answer on the island without a word. "Text only" keeps it that way until "speak again".
- **Writing for you.** "Draft a leave application" writes it, saves it in Documents, Ultron, and opens it. "In Google Docs" puts it in a new Google Doc.
- **Follow-ups** need no name for 7 seconds after an answer. While a video or other people are talking, or right after it opened or played something,
  it wants its name again, unless it knows your voice.
- **Sleep.** "Go to sleep" keeps it quiet and hides the island until you say "Ultron, wake up" or "good morning", or press **Ctrl+Shift+U**. Reminders still ring.
  The microphone stays on to hear you wake it; "stop listening" really closes it.
- **Six languages:** English, Hindi, Spanish, French, German and Portuguese. See [Languages](#languages).

<img src="docs/orb.png" alt="The island listening, thinking, and using the screen with the step and the time" width="520">

### Your day

- **Briefing.** "Good morning", "status report" or "what did I miss?". In the evening it tells you about tomorrow. Say "my city is Pune" once for the weather.
- **The 2027 vision board.** "Open my vision board", or the tray. Write what you want from the year or drop pictures on it, or say "add run a marathon to my vision board". Tick off what you reached. It stays on your computer.
- **Your webcam.** "What am I holding?" takes one picture after you click yes, shows which AI it goes to, and switches the camera off. The picture isn't saved. Needs an AI that can see, such as a free Gemini key.
- **The command centre.** "Open the command centre", or the tray: one full screen with your day, reminders, what Ultron is working on and watching, the music, and how your computer is doing. Esc closes it.
  Asked for one of these, it also shows it on the island: "what reminders do I have?", "how is my laptop doing?".
<img src="docs/centre.png" alt="The command centre: the time in the middle with the computer's health around it, your day on the left, jobs and schedules on the right" width="620">

- **Reminders and timers,** also every hour, day, weekday or week, Google Calendar and unread Gmail.
- **Messages.** WhatsApp and email drafts you can edit. With the WhatsApp app for Windows, your click on Send also presses send there, but only once Ultron has read
  your exact words in the message box. Otherwise it opens WhatsApp Web and you press send.
- **Calls.** "Call Rahul" dials from your own phone, and it says who is calling. With a phone account it can do the talking, or take messages. See [Calls](#calls).
- **Table booking.** "Book a table for four at Olive Bistro on Saturday at 8" fills in the form on known booking sites and asks before the final button, or offers
  to phone the place.

### Your computer

- **Any app.** "Open Claude" works for everything your computer lists, Microsoft Store apps included. If it can't find one, it says which names come closest.
- **Modes, or protocols.** "Study mode" and "initiate study protocol" do several steps at once. See [Modes](#modes).
- **Check-up.** "Run a diagnostic" or "why is my laptop so slow?" looks at the processor, memory, disk, battery and internet, and names the app that uses the most memory.
- **Keeping watch.** "Tell me when the download is done", "tell me when Blender is finished", "keep an eye on example.com". It watches for up to a week, looks at
  web pages every 5 minutes, and also tells your phone. Pages behind a sign-in don't work.
- **Your files.** Choose folders in the tray, then ask "what do my biology notes say about mitosis?". It says which file and page the answer came from. Reads PDF, Word,
  PowerPoint, text, web pages and CSV.

### Your screen

- **Windows.** "Move Chrome to the left", "split screen with Zen and Claude", "minimize everything". An app that isn't open is opened first.
- **Pointing and clicking.** "Click Export" and "where is the export button on my screen?" need no AI when the name is clear. "This" means what your mouse is on,
  so "what does this button do?" works too.
- **Icons without words.** "Click the search icon", "where is the settings icon?" also work when a button is only a picture. Icons that could send, delete, buy or close something wait for your yes.
- **Whole tasks.** "Drag the invoice into the Work folder." It does one step at a time, shows the step and the time, and looks again before going on.
  **Press Esc twice, say "stop", or grab the mouse to take over.**
- **Full control.** "You have full control", or the tray: tasks go on for up to 60 steps instead of 12, and buttons like Accept, Agree and Run no longer ask. Sending, paying,
  deleting and installing still ask, and passwords, banking and terminals stay off limits.
- **Videos in many tabs.** "Play the videos in all my 52 tabs" presses play in each one, about 2 seconds per tab, without any AI. While you are away from the mouse it goes round again and
  presses Next where a video is over. It only presses play and next: quizzes are yours, and it tells you which tabs need you. Taking the mouse pauses it; Esc twice stops it.
- **Closing tabs.** "Close all the tabs in Zen", "close the other tabs", "close the YouTube tabs". It does it at once and asks nothing; "undo that" brings them back if the browser is still open.
- **"Don't ask me."** Say it with a request, and harmless steps no longer ask. Sending, paying, deleting and installing still do.
- **Its own hands.** It presses buttons by asking the app directly, so your mouse stays where it is; on Windows a small red pointer shows where. Apps that don't allow that get the real mouse.
- **Everyday keys.** "Go back", "scroll down", "new tab", "copy this", "find mitosis on this page", "zoom in".
- **Searching and translating.** "Search lofi beats on YouTube", "open Google Translate and type good morning in Spanish".
- **Dictating into any app.** Click in a text box, hold **Right Ctrl**, talk and let go: the text appears there, with commas and full stops. Pick F8 or F9 instead, or switch it off, under **Hold a key to dictate** in the tray.
  Not in password boxes, terminals or banking, and it never presses Enter. If it finds no text box, it copies the text for you. "Type this: see you at five" works too.
- **Reading.** "Explain this error", "draft a reply to this message", "sum this up": it reads the window in front, or just what you selected. Scans and apps like Google Docs
  are read by text recognition on your computer. To see what a picture or video shows, it asks before taking a picture of that one window; that needs a Gemini (free),
  OpenAI or Claude key, or an Ollama model that can see.

### A mind of its own

- **It has opinions,** says when it sees a better way, and lets you decide. It can call you boss ("call me boss") and has a dry sense of humour.
- **Next steps.** After helping, it can offer one prepared follow-up. Turn the same kind down three times in a row and it stops offering it.
- **Speaks up when useful:** a meeting in 15 minutes, a nearly empty battery, a disk or memory that is almost full, or a mode you usually start around now. Switch it off with
  **Speak up when useful** in the tray.
- **Its own ideas,** off until you say "Ultron, think for yourself". Now and then it then looks at the window you are working in and offers an idea.
- **Memory.** It remembers what you tell it and notices lasting things in what you say. See, add and delete all of it under **What Ultron knows about me** in the tray.

### It learns what you mean

- **Corrections.** Say "no, I meant…" or "that's wrong". It keeps what you said and what you meant, and thinks of it when you say something similar. Correct the same sentence
  twice and it changes what it does. See and delete all of it under **Memory** in the tray's window.
- **People.** "Arjun is my brother", then "text my brother". Names it misheard are found by how they sound, and the card always shows the real name before anything is sent.
- **Undo that** takes back reminders, timers, moved windows, saved facts, modes, dark mode and watches. On Windows the volume can't be undone yet.
- **By meaning.** Ask your files how cells divide, and it finds your notes on mitosis. "What did I decide about the essay last week?" searches your old conversations.
- **It knows what you're doing:** which app is in front, whether music is playing, and what you just asked. So "make it bigger" makes sense.
- **It trains itself,** on your computer. A small neural network learns from what you say which ability you need, and a decision tree learns when you want to be offered something. Each is only used
  when it proves better. Switch it off with **Notice things about me** under **Memory**; "forget our conversations" wipes it. How they compare: [research](docs/research.md), and [Ultron next to other assistants](docs/comparison.md).
- **The exam.** **Check** in the tray's window asks your AI about 150 things people say and shows how many it gets right, without doing any of them. With several keys it compares them,
  so you can put the best free one first.

### Working by itself

- **Background jobs.** "Look into which laptop is best for students" searches and reads while you do something else, then tells you. The island shows how far a job is, with a Stop button.
  "How is it going?" and "stop the job" work too. Jobs end when Ultron closes.
- **On a schedule.** "Every Monday at 9, look up new internships", "give me the news every morning", "at 6 pm turn on the lights". Hourly, daily, on weekdays, weekly or once. If the computer was off, it does it once when it is back on, and says so.
  "What's scheduled?", "pause the internships task", "move the internships task to 10 am", or use **Schedule** in the tray's window. Looking up, opening, playing, timers and lights go by themselves; anything that sends, books, deletes or closes waits for your click.
- **Your habits.** It notices what you ask it for at the same time of day, and what you always do together, and offers to do it or to make it one phrase.

### A browser of its own

It uses the Edge or Chrome you already have, in a separate window with its own sign-ins. Your normal browser stays the one that opens for "open YouTube".

- **Tasks on websites.** "In your browser, find the cheapest USB-C cable on Amazon", "use your browser to download my timetable from the college site". It works in the background and tells you when it is done.
  Sending off a form, buying and deleting wait for your click. Downloads go to your Downloads folder; programs aren't kept.
- **Signing in.** "Open canvas.example.edu in your browser" and sign in there yourself, once. It never types passwords. When a site wants you in the middle of a task, it shows the page and waits.
- **Course videos.** "Play my course videos in your browser" plays the lessons on the page that is open there, 8 at a time and without sound, and starts the next when one ends. "Play the videos in all my tabs in your browser" takes
  the addresses from your own tabs. It only presses play and next, leaves quizzes alone and tells you which pages need you. Keep its windows open behind yours: hidden videos stop.
- **The window is yours too.** "Show me your browser", "hide your browser", "let me take over your browser", "go on in your browser", "close your browser".
- **Some sites say no** to a controlled browser, and Ultron doesn't hide that it is one. It then tells you, and offers to try on your screen in your own browser.

### Food and training

- **Food.** "I had two dosas" logs it with estimated calories and shows today's gauge. "My target is 2,200 calories and 120 grams of protein" sets your goal.
- **Training.** "Bench press, three sets of eight at 60 kilos" lights up the muscles you trained this week, and it notices your heaviest lift. "Monday is chest day with bench and dips" saves your routine.
- Both are in the briefing, and in the evening it reminds you if you forgot to log. The log stays on your computer.

### Your home

- **Smart home** through [Home Assistant](https://www.home-assistant.io) (free). "Turn off the kitchen lights", "set the heating to 21". Locks, doors and garages wait for your click.
  Make a long-lived access token in your Home Assistant profile, then add `HOME_ASSISTANT_URL=http://homeassistant.local:8123` and `HOME_ASSISTANT_TOKEN=` to the settings file and restart.

### You stay in charge

- **Your memory is safe.** Ultron keeps a copy for each of the last three days and goes back to it if the memory gets damaged. Forgetting something deletes the copies too.
- **Risky actions need a click.** Sending, calling, deleting and pressing buttons like "Pay" wait for a click on the island. A spoken yes isn't enough,
  because a voice can be misheard or imitated.
- **Honest replies.** If the AI claims it did something no tool did, you never hear the claim: it has to do it or admit it couldn't. Weather and news are looked up, not guessed.
- **Backup AI.** Save keys for several providers and choose their order in the **AI** tab. If one is busy, broken or silent for 4 seconds, the next is asked too and the quickest answers. An action that
  already ran is never run again.
- **More ways in:** your own [Telegram or Discord bot](#your-phone) on your phone, and [connected apps](#connected-apps) such as Notion and Linear.

<img src="docs/live.png" alt="The island showing the song that is playing, with a timer beside it" width="460">

## Install (Windows)

Download **[Ultron-Setup.exe](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Setup.exe)**
and open it. Windows may say "Windows protected your PC", because the app isn't signed with a paid certificate:
choose **More info → Run anyway**. Ultron then asks for an AI key; NVIDIA, OpenRouter and Gemini have free ones.
The first time it also downloads its speech models (about 900 MB); the island shows how far it is.

The installer first shows what leaves your computer, and asks whether Ultron may start with Windows; **Start with Windows** in the tray changes that later. Ultron then has an icon on your desktop.

Updates download by themselves. **Restart to update** in the tray installs one: a small window shows it working, and Ultron opens again when it is done.
The **Version** line in the tray shows which one you have and how the update is going; click it to look again.
Other settings go in the settings file, which **Open the settings file** in the tray opens.

To remove it: quit Ultron, then **Settings → Apps → Installed apps → Ultron → Uninstall**. What it remembers stays in the folder `.ultron` in your user folder until you delete that too.

## Install (Mac)

Download **[Ultron-Mac-arm64.dmg](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Mac-arm64.dmg)** for Macs with an
Apple chip (M1 and newer; Intel Macs aren't supported), open it and drag Ultron to Applications.
The app isn't signed with a paid certificate, so the first time macOS refuses to open it: go to **System Settings → Privacy & Security**, scroll down and choose
**Open Anyway**. Allow the microphone when it asks. Ultron sits in the menu bar. It can't update itself on a Mac: click **Version** in its menu to get the newest one.

## Install (Linux)

Download **[Ultron-Linux.AppImage](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Linux.AppImage)**, allow it to run
(Properties → Executable) and open it; it updates itself. On Ubuntu and Debian you can use
**[Ultron-Linux.deb](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/latest/download/Ultron-Linux.deb)** instead. It needs a 64-bit Intel or AMD processor.
On GNOME the tray icon needs the AppIndicator extension.

To read windows and pictures it uses two packages that most systems have or offer; the .deb asks for them itself: `at-spi2-core` and `tesseract-ocr`. Copying text on Wayland needs `wl-clipboard`. Firefox, Zen and Qt apps describe
their buttons when Ultron opened them. Chrome and Chromium only do when started with `--force-renderer-accessibility`; otherwise Ultron reads the words in a picture of the window.

## What differs per system

| | Windows | Mac | Linux |
|---|---|---|---|
| Talking, the island, reminders, memory, files, calendar, mail, phone, connected apps | ✓ | ✓ | ✓ |
| Opening apps, volume, music keys, dark mode | ✓ | ✓ | ✓ |
| A browser of its own | ✓ | ✓ | ✓ |
| Closing apps by voice | ✓ | ✓ | ✓ with X11 |
| Song on the island | ✓ | Spotify and Music | ✓ |
| Reading the window in front | ✓ | new | ✓ |
| Pressing buttons and filling in boxes | ✓ | new | ✓ |
| Holding a key to dictate | ✓ Right Ctrl | new, Right Option | ✓ with X11 |
| Mouse, keys, dragging, moving windows, pointing at things, Esc twice to stop | ✓ | new | ✓ with X11 |
| Pressing send in WhatsApp, calls through Phone Link | ✓ | – | – |

**New on the Mac** means: built, but hardly tried on a real one yet. macOS asks once to allow it: **System Settings → Privacy & Security → Accessibility**, and Screen Recording for reading pictures. Please report what goes wrong.

**X11 or Wayland?** Linux has two ways of showing windows. X11 lets Ultron do everything it can on Windows. Wayland, which many systems use now, keeps apps apart on
purpose: there Ultron reads the window you are in, presses its buttons and fills in its boxes, but can't move the mouse, press keys or switch windows, and only "stop" stops it.
If your login screen lets you choose a session, pick one with **X11** or **Xorg** in its name for the full set.

## If something doesn't work

**If Ultron doesn't open,** a window says why; send a picture of it. What it said while starting is in `.ultron\start.log` in your user folder.

**Check Ultron** in the tray tries the microphone, speaker, AI keys, calendar, screen reading, finding apps, WhatsApp, Phone Link and music. It says
what is working, not working or not installed, and how to fix it. It never sends a message or makes a call.

**Save a problem report** in the tray makes a text file that is safe to share: versions, switches, check results, errors and how long you usually wait for an answer and for what, without
what you said, names, numbers, emails, file contents or keys. You read it before you save it. Don't share `ultron.log`
instead: that one holds what you said.

**Light mode** in the tray is for slower laptops. It uses smaller models and simpler voices (Norman and Kristin), and looks around
less often. Measured on one computer, with two processor cores for the models:

| | Normal | Light |
|---|---|---|
| Memory for hearing and speaking | 1260 MB | 420 MB |
| Time to work out a short request | 0.2 s | 0.1 s |
| Time until a sentence is ready to be spoken | 1.1 s | 0.1 s |
| Words it gets wrong, clear recording | 2 to 3 in 100 | 3 to 4 in 100 |
| Words it gets wrong, echo and noise | 9 to 10 in 100 | 16 to 20 in 100 |

The small listening model knows only English, so in other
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

The meaning model (83 MB) downloads by itself a little later. Light mode does without it.

Create `~/.ultron/.env` (Windows: `C:\Users\<you>\.ultron\.env`) with one AI key:

```ini
# Free: NVIDIA_API_KEY, OPENROUTER_API_KEY, GEMINI_API_KEY, MISTRAL_API_KEY, ZAI_API_KEY (GLM) or GROQ_API_KEY (few questions per day)
# Paid: OPENAI_API_KEY, ANTHROPIC_API_KEY or DEEPSEEK_API_KEY
# Anything else that works like OpenAI: OWN_URL, OWN_MODEL and OWN_API_KEY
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

Telegram or Discord, or both. The pairing and the safety are the same.

**Telegram**

1. In Telegram, message **@BotFather**, send `/newbot` and follow the steps. It gives you a token.
2. Add `TELEGRAM_BOT_TOKEN=` with that token to `~/.ultron/.env` and start Ultron again.
3. In the tray choose **Connect my phone → Telegram**, and send the code it shows to your bot.

**Discord**

1. On [discord.com/developers](https://discord.com/developers/applications) choose **New Application**, then **Bot → Reset Token**, and copy the token. Switch **Public Bot** off if you can.
2. Add `DISCORD_BOT_TOKEN=` with that token to `~/.ultron/.env` and start Ultron again.
3. Discord only lets a bot write to people it shares a server with. So under **OAuth2 → URL Generator** tick `bot`, open the address it makes and add the bot to a server of your own. It needs no permissions there.
4. In the tray choose **Connect my phone → Discord**, and send the code to your bot as a private message.

Only the chat you paired is ever answered, and never a Discord server. Your computer has to be on and awake. Reminders arrive on both. Things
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

Choose one under **Language** in the tray. Michael, George and Heart speak only English; the others are spoken by Atlas or Maya. Hindi also needs a larger
speech model (about 560 MB, and roughly 1.5 GB more memory), and takes a few seconds longer to understand you.
You still call it "Ultron". Buttons, and commands that skip the AI, stay in English, and so do phone calls.

## If it doesn't hear you

Press **Ctrl+Shift+U** and talk: that skips the wake word. If it misses its name often, type
"learn my voice"; it also learns how you say "Ultron", also in a noisy room. The top line of the tray menu shows the state of the voice.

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
| `ULTRON_BROWSER=C:\path\chrome.exe` | Which Edge or Chrome its own browser uses |
| `ULTRON_THINK=1` | Let the AI think before it answers: slower, sometimes smarter |

## If links open in a small window in Zen

That is Zen's own "Little Zen". Turn off opening links from other apps in it in Zen's settings, under **Links**.

## If it can't use an app

Run this, click the app within 5 seconds, and it lists what Ultron can read there:

```bash
uv run --no-sync ultron --screen-test
```

A short or empty list means the app doesn't describe its controls (many games and drawing apps don't). Ultron then reads the words
in a picture of the window, which stays on your computer, and can click those. In such an app, buttons with only a picture on them stay hidden to it.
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
| `ultron/dictate.py` | Holding a key to dictate |
| `ultron/doorbell.py` | Hearing your doorbell |
| `ultron/voiceid.py`, `ultron/voices.py` | Knowing your voice, and those of your family and friends |
| `ultron/echo.py` | Taking its own voice out of the microphone, so you can talk over it |
| `ultron/models.py` | Downloads the speech models once and checks them |
| `ultron/screen.py` | Windows: moving windows, reading controls, mouse and keyboard |
| `ultron/linux.py`, `ultron/mac.py` | The same on Linux and on a Mac |
| `ultron/pilot.py` | Using apps step by step, and the rules for what needs your yes |
| `ultron/jobs.py`, `ultron/tabs.py` | Background jobs, and playing the videos in every tab |
| `ultron/browser.py`, `ultron/web/page.js` | Its own browser: starting it and talking to it |
| `ultron/errands.py` | Tasks and course videos in that browser, and their rules |
| `ultron/schedule.py` | Tasks on a schedule |
| `ultron/habits.py` | What you usually do, and when |
| `ultron/fitness.py` | Food and training |
| `ultron/house.py` | The smart home |
| `ultron/basics.py` | Closing windows, lock, sleep, restart, brightness, screenshot, the problem report |
| `ultron/icons.py` | What a picture on a button means |
| `ultron/look.py` | Questions about the screen, and the clipboard |
| `ultron/routines.py` | Modes: one phrase, several steps |
| `ultron/memory.py` | What it knows about you, and what it may pick up |
| `ultron/whatsapp.py` | Pressing send in the WhatsApp app |
| `ultron/playing.py` | Music and charging for the island |
| `ultron/meaning.py` | What a sentence means, as numbers |
| `ultron/abilities.py` | Which abilities fit a request |
| `ultron/exam.py`, `ultron/data/` | The exam and its questions |
| `ultron/quick.py` | Keys, searching on sites, Google Translate, documents |
| `ultron/learning.py` | The neural network and the decision tree it trains |
| `ultron/lessons.py` | Learning from corrections |
| `ultron/people.py` | Who people are to you, and misheard names |
| `ultron/recall.py` | Finding old conversations |
| `ultron/undo.py` | Taking things back |
| `ultron/files.py` | The index of your documents |
| `ultron/notice.py` | Speaking up by itself |
| `ultron/status.py` | The briefing, the check-up of the computer and early warnings |
| `ultron/lookout.py` | Keeping watch on a program, a download or a web page |
| `ultron/ideas.py` | Its own ideas, its principles, and what it may never offer |
| `ultron/telegram.py`, `ultron/discord.py` | Your phone |
| `ultron/apps.py` | Connected apps (MCP) |
| `ultron/languages.py` | What each language needs |
| `ultron/day.py` | Calendar and mail |
| `ultron/booking.py` | Finding a booking page or phone number |
| `ultron/calls.py` | Your phone, Ultron's own calls, and noticing incoming ones |
| `ultron/sip.py` | The internet phone line |
| `tests/windows_desktop.py` | Tries it all on a real Windows desktop, on GitHub |
| `tests/zen_desktop.py`, `tests/mac_desktop.py` | The same in the real Zen browser, and on a Mac |
| `tests/linux_desktop.py` | Tries its eyes and hands on a real Linux desktop |
| `tests/speak_and_hear.py` | Lets the finished app speak and understand itself, on every system |
| `ultron/llm.py` | Talking to your AI providers, and going on to the next one |
| `ultron/checks.py` | Check Ultron |
| `ultron/report.py` | The problem report |
| `ultron/server.py` | Local server and WebSocket |
| `ultron/web/island.html` | The island |
| `ultron/board.py`, `ultron/web/board.html` | The vision board |
| `ultron/camera.py` | One look through the webcam |
| `ultron/web/centre.html` | The command centre |
| `ultron/web/home.html` | The window for modes, memory and your AI key |
| `ultron/settings.py` | Tray menu choices |
| `ultron/panels.py` | The island's looks, and what it can show |
| `ultron/system.py` | What differs per system: finding and opening apps, sound, dark mode |
| `ultron/safety.py` | Hiding keys, card numbers and codes |
| `ultron/store.py` | The local database |
| `ultron/config.py` | The settings file and the AI providers |
| `shell/` | The transparent, always-on-top window (Electron) |
| `shell/bundle.py` | Packs Python and the backend for the installer |

**A new version.** Set the same version in `shell/package.json` and `pyproject.toml`, run `uv lock`, commit, then
[publish a release](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/releases/new) with a new tag such as `v1.2.1`. GitHub tests it and adds the files for Windows, Mac and Linux.
If GitHub has no Mac free, the others are still published; choose **Re-run failed jobs** later. Installed copies on Windows and the AppImage then offer the update.
To build one yourself, in `shell`: `npm run bundle && npm run dist`, on the system it is for. Pushing to a `claude/` branch tests and packs it for all three systems without publishing.

## Privacy and safety

- Audio stays on your computer. The text of a request goes to the AI model you chose, and to your next provider if that one fails.
- Messages, emails and calls always wait for your click, enforced in code and not by the AI.
- On screen, sending, buying, deleting, installing and similar steps wait for your click, each time. It
  recognises these by the names of buttons, so watch it with anything important. It never types
  passwords or card numbers, and stays out of terminals, password managers and banking windows.
- Its own browser listens to Ultron only, through a private pipe and not through a network port. Its sign-ins are in `~/.ultron/browser`; delete that folder to sign out everywhere. The text and buttons of the pages it works on go to
  your AI model. It stays away from banking, quizzes, and addresses inside your home network.
- Some Linux apps (GTK 4) give out hidden passwords like ordinary text. So there Ultron never reads what is written in their one-line boxes.
- To use an app, the names of the controls and text in that window go to your AI model. The tray menu can turn this off.
- With "its own ideas" on, the text of the window in front goes to your AI model at most every 15 minutes, and only when you stay in it and
  its text changed. Chats, mail, banking, sign-in and private browsing windows are skipped, by the app and the window's title. It can't offer to
  message, call, buy or delete.
- When an app doesn't describe its controls, a picture of its window is read on your computer and thrown away. Only the words go to your AI model.
- A picture of a window is sent anywhere only after your click, and only of the window named on the card. If you saved a key for Gemini, OpenAI or
  Claude it goes to the first of them; otherwise a local Ollama model looks at it and it stays on your computer.
  `ULTRON_VISION_MODEL` picks another model from your provider.
- What it got wrong and what you meant is kept there too. The few corrections that fit go to your AI model with a request. **Copy to share** in the exam leaves your own sentences out.
- With each request, your AI model is told the name of the app in front and whether something is playing, but not the window's title. Private apps are left out, and "Let Ultron use my screen" switches it off.
- The meaning model runs on your computer. `~/.ultron/meaning.db` holds only numbers, not your texts.
- The index of your files stays in `~/.ultron/files.db`. Only the few passages that match a question go to your AI model.
  Files with names like "passwords" are skipped, and so are ones that exist only in the cloud.
- What you send through Telegram or Discord passes through their servers, like any bot chat.
- Connected apps get what you ask them to do. Anything an app doesn't mark as read-only waits for your click, each time.
  Sign-ins are kept in `~/.ultron/apps`.
- When Ultron talks on the phone, speech is turned to text on your computer; the text goes to your AI model
  and is saved in `~/.ultron/ultron.db`. No sound is recorded. Calls between you and the provider are not
  encrypted. Your name and number are given to restaurants you book.
- The briefing and the check-up are put together on your computer, and the usual ways of asking for them don't involve the AI. Your city goes to [Open-Meteo](https://open-meteo.com) for the weather.
- A page it watches is read straight from the website, and its text is kept in `~/.ultron/ultron.db` until the watch ends. Its words are never spoken or sent to the AI.
- Calendar entries and the start of unread emails also go to your AI model when you ask about them.
- After a web search, an email, a file, a connected app or anything read on screen, anything that would change something also needs your click, so a stranger's text
  can't make Ultron act.
- What it learns about you stays in `~/.ultron/ultron.db`; the facts are sent to your AI model along with requests. After a chat,
  your own words from it are sent there once more to look for lasting facts. It never learns from web pages, emails, files or the
  screen, or from a voice it knows isn't yours. It is told to leave out health, money, religion, politics and secrets, and the code
  checks for them too, but look through the list now and then. **Notice things about me** switches it off.
- Your last 2000 exchanges are kept in `~/.ultron/ultron.db`, so it can find old conversations. Only the few that fit a question go to your AI model.
  Say "forget our conversation" to delete them.
- Questions about news, scores or prices go to a web search. Ones that mention you or your
  messages are never searched automatically.
- Keys, card numbers and one-time codes are hidden before text goes to a model.
- The voices of others are kept as numbers in `~/.ultron/guests.npz`, never as sound; ask people before you teach it theirs. What a guest asks isn't saved, and their conversation holds nothing about you. Very similar voices, such as brothers, may be mixed up.
- Until you say "learn my voice", anyone in the room can ask it things; risky actions still need your click. Voice ID keeps honest
  people out; it is not a lock, and a recording could fool it. Tried on recordings of 38 people reading aloud, with the echo and
  noise of a desk added, it turned the right person away 6 times in 100 and let a stranger in 3 times in 1000. From
  across the room it turned the right person away about 1 time in 4. Real rooms and microphones will differ.
- Talk that isn't for Ultron is checked for its name on your computer, then forgotten. What you say
  *to* it is written to `~/.ultron/ultron.log` on your computer so problems can be found. The problem report never copies from it.

## Credits

What comes next is in the [roadmap](ROADMAP.md).

The idea and feature set were inspired by [OpenUltron](https://github.com/codeWithNitish01/OpenUltron)
and [OpenJarvis](https://github.com/open-jarvis/OpenJarvis). The code here is written from scratch.
JARVIS, FRIDAY and Ultron are characters of Marvel; this is a fan project with no connection to Marvel.

Speech runs on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), with NVIDIA's Parakeet TDT 0.6B v3
and, in light mode, Parakeet TDT-CTC 110M (both CC BY 4.0) for speech to text, Silero VAD, the most human voices of [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) (Apache 2.0), the natural voices of
[Supertonic 3](https://github.com/supertone-inc/supertonic) (OpenRAIL-M: its licence lists uses that aren't allowed, such as impersonating people),
[Piper](https://github.com/rhasspy/piper) voices trained on public-domain recordings
(`siwis` is from the SIWIS corpus, CC BY 4.0), and the
ResNet34 speaker model from [WeSpeaker](https://github.com/wenet-e2e/wespeaker), trained on VoxCeleb (CC BY 4.0).
Meaning is worked out by [all-MiniLM-L6-v2](https://www.sbert.net) (Apache 2.0). Voice ID was tuned on [LibriSpeech](https://www.openslr.org/12) (CC BY 4.0).
Hindi uses OpenAI's Whisper large-v3-turbo (MIT). Its two voices, `pratham` and `priyamvada`, are CC BY-NC-SA 4.0:
fine for personal use, not for anything commercial.

## Code signing policy

The Windows installer isn't signed yet. How it will be done, and by whom: [code signing policy](docs/code-signing-policy.md). What leaves your computer: [privacy policy](PRIVACY.md).

## Licence

Ultron's own code is under the [MIT licence](LICENSE): use it, change it and share it, as long as that notice stays with it. The speech models and libraries it uses keep their own licences.
