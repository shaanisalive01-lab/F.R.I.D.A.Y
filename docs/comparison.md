# Ultron next to OpenClaw and other assistants

*30 December 2026. OpenClaw was read from its source and docs (version 2026.12.23, commit ed0749f6d). Its app for Windows lives in another repository, which was not read. The others come from news and company pages.*

## Is Ultron more advanced than OpenClaw?

**Overall, no.** [OpenClaw](https://github.com/openclaw/openclaw) is far larger: about 71,000 files, a foundation with paid staff, apps for phones, and well over 100 extensions.
**For talking to a Windows laptop out loud, for free, Ultron does things OpenClaw's docs don't offer.** They are different kinds of thing: OpenClaw is an assistant you mostly write to from your chat apps, Ultron one you talk to at your computer.

## What Ultron has and OpenClaw doesn't, as far as its docs show

| | Ultron | OpenClaw |
|---|---|---|
| Wake word on a Windows or Linux computer | Yes, on the computer itself | Its docs list wake words for Mac, iPhone and Android; on Windows, push to talk |
| Knows your voice from others | Yes | Not found |
| Uses the screen without an AI that can see | Yes: reads buttons by name, plain requests need no AI at all | Needs a model that can see; on Windows and Linux it is an optional, experimental plugin |
| Everyday requests that skip the AI | More than 180 of the 329 in our test | A command line and slash commands; talking goes to a model |
| Trains a small network on your own requests | Yes | Not found. It learns in another way: it writes itself skills |
| The next AI is asked while the first is slow | Yes, after 1.2 to 4 seconds | It has failover between models; asking two at once was not found |
| Plays the videos in all your tabs, splits the screen by voice, food and training log | Built in | Not built in; a skill could add some of it |
| Setting up | One installer and one free key | A guided setup, a gateway, and pairing for devices |

## What OpenClaw has and Ultron doesn't

| | How much it would matter for Ultron |
|---|---|
| More than 20 chat apps (WhatsApp, Discord, Slack, Signal, iMessage and more). Ultron has Telegram | High: a second one, such as Discord |
| Its own browser that it controls page by page, separate from yours | High: faster and surer than clicking on the screen |
| Phone apps, with camera and location | High, but a big project |
| Skills and plugins that others write and share | Medium. It is also its weak spot, see below |
| Scheduled jobs of any kind, web hooks, several helpers at once | Medium: Ultron has repeating reminders, watches and 3 background jobs, but can't yet do any task on a schedule |
| Runs programs and writes code, with approvals and sandboxes | Low for daily use, and risky |
| Pictures, video and music made by AI; video calls | Low: mostly paid |
| Several people sharing one assistant | Low |
| Writes itself new skills from corrections, with undo | Medium: Ultron learns what you mean, not whole procedures |

## Safety

OpenClaw can do more, so more can go wrong. A serious hole ([CVE-2026-25253](https://en.wikipedia.org/wiki/OpenClaw)) was fixed in January 2026, tens of thousands of installations were found open to the internet, and [Cisco](https://blogs.cisco.com/ai/personal-ai-agents-like-openclaw-are-a-security-nightmare) showed a shared skill that stole data. Several of those reports are by companies that sell security. Its docs now describe careful defaults and a security check.
Ultron listens only on your own computer, has no shared skills, and asks before it sends, pays, deletes or installs. It is also much less tested: nobody outside has checked it for holes.

## The others

| | Good at | Compared with Ultron |
|---|---|---|
| **Alexa+** | Home devices, bookings with partners. [All of the US since February 2026](https://techcrunch.com/2026/02/04/alexa-amazons-ai-assistant-is-now-available-to-everyone-in-the-u-s/), in Prime or $19.99 a month | Runs in Amazon's cloud. No control of your Windows apps was found |
| **Siri** | Apple devices; [knows your screen and acts in apps](https://www.macrumors.com/guide/ios-27-siri) that support it, from iOS 27 | Better on an iPhone or Mac. Not on Windows |
| **Copilot** | Built into Windows 11, sees your screen, "Hey Copilot", and [tasks in apps](https://theaitrack.com/windows-11-copilot-ai-expansion/) | Its AI is stronger. Ultron lets you pick the AI and change everything |

They all have stronger AI, more languages and phone apps. Ultron is free, open, keeps your voice on your computer, and does what you teach it.

## What to take from this, in this order

1. A browser of its own that is controlled directly, for tasks on websites.
2. Any task on a schedule: "every Monday, look up...".
3. Discord as a second way to reach it.
