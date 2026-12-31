# What else could make Ultron better

*29 December 2026. About 30 sources from 16 web searches. Confidence: high for what was measured on Ultron itself, medium for the rest.*

**Read this first.** Only the two project pages marked "read in full" were read completely. The others were judged from search summaries, so check a number there before relying on it. Several papers are preprints.

How Ultron compares with OpenClaw, Alexa, Siri and Copilot: [comparison](comparison.md).

## In short

- A tiny trained network is worth it for understanding requests. A decision tree is not, but it suits tables such as when to interrupt you.
- Training a language model at home is not worth it on a laptop: small models on top of the meaning model get most of the gain in a fraction of a second.
- A separate model that hears whether you have finished talking was not good enough. The full stop that the speech model writes already says it, and halves the times you are cut off.
- The database is not what makes Ultron slow. The AI provider is.

## 1. Machine learning on your own computer

**Which ability a request needs: a one-layer network. Built.** Measured on Ultron's exam, whose questions are never trained on (133 requests, 310 examples, 68 abilities):

| Method | Right first time | In the top 3 | In the top 8 |
|---|---|---|---|
| Nearest example (before) | 53% | 83% | 95% |
| Logistic regression | 67 to 69% | 90% | 96% |
| Network with a hidden layer | 70% | 87% | 94% |
| Random forest | 53% | 72% | 89% |
| Decision tree | 12% | 14% | 24% |

The one-layer network was chosen because the bigger one was no better overall. As shipped it scores 68% and 90% on the 126 requests that stand on their own, trains in 0.15 seconds and answers in under a millisecond. This fits what others found: small models on sentence numbers rival language models at sorting requests, and are far faster ([Intent Detection in the Age of LLMs](https://arxiv.org/html/2410.01627v1), [a 2026 preprint on agent caching](https://arxiv.org/pdf/2602.18922)).

**Why it matters: fewer tools for the AI.** More tools to choose from makes models worse, small ones most ([preprint](https://arxiv.org/pdf/2603.11495)). One study got nearly the coverage of 50 tools by showing about 7 ([How Many Tools Should an LLM Agent See?](https://arxiv.org/pdf/2605.24660)).

**When you want an offer: a decision tree. Built.** Trees and networks are close on tables, and tuning often matters more than the choice ([comparison over 176 datasets](https://arxiv.org/html/2305.02997v4)). A tree is small and readable. Ultron waits for 30 answers, then uses it only if it predicts your latest ones better than plain counting. It has only been tested with made-up patterns so far.

**Which app you open next: keep counting.** One study found that simple frequency had the highest precision ([Context-Based Prediction of App Usage](https://ar5iv.arxiv.org/html/1512.07851)). Ultron's habits already work that way. No direct comparison with trees was found.

**Have you finished talking? Tried, and left out.** [Smart Turn](https://github.com/pipecat-ai/smart-turn) (read in full) hears it from your tone: free (BSD), 8 MB, 23 languages. Measured here on 211 recordings of people reading aloud (LibriSpeech), it called 80% of whole sentences finished, but also 64% of sentences cut off at a pause, at 57 ms each. Pauses in reading are not quite pauses in talking, so this is a hard test, but it would have cut people off. Ultron goes on deciding by your words.

**What works instead, and is free. Built.** The speech model puts a full stop only when a sentence sounds over. Without one, Ultron now waits 1.7 seconds instead of 0.6. Measured on [real people talking](https://huggingface.co/datasets/pipecat-ai/human_5_all) (BSD),
600 recordings that were not looked at while making the rule, half of them cut off in the middle:

| | Before | Now |
|---|---|---|
| Cut off in the middle of a sentence | 30.7% | 17.0% |
| Finished, but kept waiting | 1.3% | 2.7% |
| Average wait after a finished sentence | 0.61 s | 0.63 s |

"Cut off" means that it would wait less than 1.2 seconds; how long these people really paused isn't known. The rule was made on 2,121 other recordings, 721 of them from [a second collection](https://huggingface.co/datasets/pipecat-ai/human_convcollector_1) (CC BY 4.0) with more hesitant talk: 59% before, 28% with the full stop alone.
Of 32 everyday requests in Ultron's own voice, one waits longer, and plain commands never do. The small model of light mode writes no full stops, so there the old rules stay. Smart Turn did better on these recordings (1 to 12% cut off), but its makers publish them as training
data, so that says little; on recordings it didn't know it failed, see above.

**A wake word tuned to your voice. Built, in another way than planned.** Tried on [Speech Commands](https://arxiv.org/abs/1804.03209) (CC BY 4.0), real people saying a word several times:

- **A pattern of your voice** (how three recordings sound, compared with what is heard) was left out. 140 people: at 1 false alarm in 200 words it found 62% of the words in a quiet room and only 15% in a noisy one. The model Ultron has finds 70% and 65% without any false alarm.
- **Your own misspellings** are what helps. In noise the name is mostly heard, but written down as something else ("Old Tron"). "Learn my voice" now plays your five sentences back to itself with six kinds of noise and remembers how the name comes out.
  The recordings are thrown away. 43 people calling "Marvin" or "Sheila", with real noise that wasn't used for learning:

| | Before | Now |
|---|---|---|
| Quiet room (20 dB) | 95% | 95% |
| Some noise (10 dB) | 93% | 93% |
| Noisy (5 dB) | 76% | 82% |
| Very noisy (0 dB) | 51% | 60% |
| Taken for the name in 2,121 pieces of ordinary talk | 0.06% | 0.08% |

With "Ultron" itself it could only be tried on 12 computer voices, some with an accent: 117 of 180 heard instead of 111, and no false alarm in 60 other sentences.

**Who is speaking. Built.** The model behind Voice ID also tells several people apart, so nothing was added. Measured on the 40 readers of [LibriSpeech](https://www.openslr.org/12) dev-clean (CC BY 4.0) with real room noise: you and 3 others known,
five sentences each, a margin of 0.05 between two people:

| Seconds of speech | You are known | Guest named right | Wrong guest | Guest taken for you | Stranger taken for a guest |
|---|---|---|---|---|---|
| 1.2 | 78% | 83% | 0.1% | 0.00% | 0.9% |
| 2 | 95% | 96% | 0.0% | 0.00% | 1.9% |
| 3 | 95% | 95% | 0.1% | 0.00% | 0.4% |

Who isn't named is mostly turned away, not mixed up. With 5 others, a stranger passes for one of them up to 3 times in 100, so 5 is the most. Brothers and sisters can sound much more alike than these readers do; that was not measured.

**Icons without words. Built.** A network of 200 KB, computed with numpy in 3 ms for each icon, no new library. Trained on ten free icon sets (Tabler, Bootstrap, Lucide, Phosphor, Ionicons, Material Design Icons, Remix, Feather, Eva and Heroicons; MIT, ISC and Apache 2.0)
and tried on four it never saw (Microsoft's Fluent, Google's Material Symbols, Font Awesome and GitHub's Octicons), at 16 to 32 pixels, light and dark: 47 kinds of icon are named right 75% of the time and wrong 0.8%, the rest stays unnamed. 5% of other pictures get a name they shouldn't.
That is why only harmless icons, such as search or play, are pressed without asking.

**The doorbell. Built.** Tried on [FSD50K](https://huggingface.co/datasets/Fhrozen/FSD50k) (CC BY 4.0): 144 real doorbells and 850 other sounds. A general model ([CED](https://github.com/RicherMans/CED), 6 MB) finds only 35% of them if it may never take something else for a bell.
Knowing *your* bell works better and needs no model: you ring it once, and Ultron keeps which notes stand out, and when. 69 of 90 bells had notes enough to learn; the others are buzzers, or were recorded from far away. Those 69, played back in a computed room with echo, were heard 100% of the time when quiet,
88 to 90% with noise, and 86 to 90% with talk or music over them. Another sound was taken for the bell 0.07% of the time, another doorbell 3%. The echo was computed, so a real hallway may be harder.

**"Is he talking to me?" Built in a small, safe form.** Tried on 16,656 lines of real meetings ([AMI](https://groups.inf.ed.ac.uk/ami/corpus/), CC BY 4.0) and 30,684 lines of written conversations ([SODA](https://huggingface.co/datasets/allenai/soda), CC BY 4.0):

- **Guessing from the meaning** was left out. Trained on what people ask Ultron and on ordinary talk, and tried on other meetings and on the exam: if it may be wrong once in 100 lines, it catches only 40% of the requests.
- **Exact plain commands** almost never come up in talk. Volume, timers, music, dark mode and opening an app or site: once in all 47,340 lines ("start over", which no longer counts). Together with your voice that is safe enough to work without the name.

**How long answers take with a free key.** Measured on 31 December 2026 with NVIDIA's free `nemotron-3.5-lightning-30b-a3b`, through Ultron itself, from a computer in a data centre. Time from your request as text until the first words can be spoken; hearing and speaking come on top:

| Kind of request | Usually | 9 out of 10 within | Slowest | Tried |
|---|---|---|---|---|
| Plain commands, without AI | 0.01 s | 0.01 s | 0.01 s | 15 |
| Questions and talk | 0.6 s | 1.0 s | 2.1 s | 18 |
| Doing something, such as a reminder | 1.3 s | 2.5 s | 5.3 s | 18 |
| Looking something up (without the time of the website itself) | 1.5 s | 4.5 s | 7.7 s | 9 |

One request in these 60 failed with a short error at the provider. With one key nobody took over, so Ultron now asks the only provider once more.

**Why Ultron was slow, and got simple things wrong. Fixed.** Measured on 31 December 2026 with a real free NVIDIA key:

- **Using the screen went round in circles.** The AI was never told what is written in a text box. So it typed, saw an empty box, and typed again: 35 looks and 60 seconds for "write milk and eggs, then press Export", until the free limit was used up. Now it sees the contents (never of a password box),
  is told when a button simply shows nothing, and the same step can't be repeated for ever. Five small tasks on a real window: 2 right and 42 s each before, 5 right and 10 to 13 s each after, both with `qwen4-35b-a3b`.
- **Making the voice takes longer than the AI.** The good voice needs 0.9 s for "Timer set for 10 minutes." on two cores and 2.1 s on one; the AI's first words take 0.8 s. So short sentences are kept once made, the most common ones are made beforehand, what an action says about itself is spoken
  without asking the AI for a nicer sentence first, and there is a fast voice to choose: 0.09 s for the same sentence. The int8 version of the good voice was left out: it is 2 to 3 times *slower* on these processors. More threads than cores nearly double the time.
- **Which free AI.** The same 45 questions of the exam: Nemotron 3.5 Lightning 69%, Nemotron 3 Ultra 78% and no slower, Nemotron 3.5 Super 33%. GLM 5.3 Flash, MiniMax M3.1 Flash, Kimi K3.1 Pro and Nemotron 3.5 Bolt gave no answer within 45 s. Ultra's free limit is small (about 6 quick questions, then up to 40 s of rest),
  but it counts for each model, so Lightning steps in.
- **A hint from Ultron's own network.** When it is at least 30% sure it is right 53 of 59 times, more often than the AI. Told about it, Ultra gets 146 of 172 questions right (85%). Before, the exam gave 131 of 189 (69%) for the questions that need an AI.
  How much of that is the hint isn't known: on the same 45 questions it didn't help the small Lightning at all (31 right without it, 30 with it), and Ultra got 78% there without it.

**Doing things on the screen, tried with real apps.** On 31 December 2026 with a text editor, a calculator, a file manager and a form on Linux, and a free NVIDIA key. Ten tasks, such as "write hello world and save it" or "rename notes.txt to ideas.txt":

| | Right | Time for each |
|---|---|---|
| Version 1.8.0: one step for each question to the AI | 2 of 10 | 13.9 s |
| Now: a whole plan from one question, carried out and checked by Ultron itself | 9 of 10, twice | 6.6 s, most of them 2 to 5 s |

Ultron was improved on exactly these tasks. Of six new ones it did five. What still fails: "replace cat with dog everywhere" in Mousepad's own box, where it even said that it was done.
What made the difference: all steps from one answer; controls found by name at the moment they are needed; waiting until a box has really opened, and stopping when it hasn't (before, it typed the search words into the document and saved it); knowing the usual shortcuts; looking once more after going through other windows.
The big free model does this well and the small one doesn't, so a used-up limit now only keeps the big one away for 20 seconds instead of 60. `qwen4-35b-a3b`, which did the screen tasks in 1.8.0, gave no answer in 12 seconds five times out of five, and is out.

**Not worth it now:** training or fine-tuning a language model on the laptop, and training wake words from nothing.

## 2. Features others have

- **Dictation into any app.** [Handy](https://github.com/cjpais/Handy) does only this, offline, and is popular. **Built:** hold a key, talk, let go.
- **Memory, proactive alerts, confirmations for risky actions, MCP tools** are common in similar projects such as [Ari](https://github.com/DO0OG/Ari-VoiceCommand). Ultron has all of them.
- **Plugins** that others can write are in some of those projects. Ultron has connected apps (MCP) for that.

## 3. Behind the scenes

- **Waiting for the AI. Built.** Ultron learns how quick each provider usually is, and asks the next one after 1.2 to 4 seconds instead of always 4. Starting the answer before you have finished helps too, but one supplier puts the price at 50 to 70% more AI calls ([latency playbook](https://huggingface.co/blog/dvalle08/voice-agent-latency-playbook)), which is a lot on free limits.
- **Sending easy questions to a small model** saves money ([RouteLLM](https://github.com/lm-sys/RouteLLM) reports over 2x). Ultron's models are free already, so this would add risk for little. Not now.
- **Remembering answers to similar questions** gives wrong answers when "similar" isn't the same, and the safe setting rarely helps ([vCache](https://arxiv.org/html/2502.03771v5), [InfoQ](https://www.infoq.com/articles/reducing-false-positives-retrieval-augmented-generation)). Not now.
- **Database.** Measured here: 0.2 ms to read, 1.4 ms to write. The faster [WAL mode](https://www.sqlite.org/wal.html) would change nothing you notice.
- **Copies of the memory. Built.** One a day, three kept, made the way [SQLite recommends](https://sqlite.org/backup.html). A damaged memory goes back to the last good copy. "Forget" deletes the copies too.
- **Tricks hidden in web pages.** Researchers broke 12 recent defences, most of them over 90% of the time ([The Attacker Moves Second](https://arxiv.org/abs/2510.09023)). What helps is limiting what the AI may do after reading strangers' text ([design patterns](https://arxiv.org/html/2506.08837v3)). Ultron already does that: such actions wait for your click. This is why full control still asks before sending, paying, deleting or installing.

**A browser of its own. Built.** Edge or Chrome is controlled through a private pipe, the way [Chrome's DevTools protocol](https://chromedevtools.github.io/devtools-protocol/) offers it. No port is opened, so other programs have
nothing to connect to, and closing the pipe closes the browser. Measured on Linux with Chrome 159 and small test pages:

| | Seconds |
|---|---|
| Starting the browser | 0.2 |
| 5 lessons open and playing | 0.76 |
| 8 lessons open and playing | 0.69 |
| The next lesson in the same 8 windows | 0.25 |
| 5 lessons on GitHub's Windows machine, which is slow and has no graphics card | 2.6 |
| 5 tabs on that machine's screen, the old way | 7.1 |

It used 295 MB when empty and 811 MB with 8 of these tiny videos; real courses need more. **Tabs don't work for videos:** the browser doesn't load a video in a tab that was never visible, and pauses one without sound
when it is hidden. Telling the page that it is being watched would get around that, but it is a lie to the website, so each lesson gets a small window of its own instead, which may be behind yours.
Websites can also see that the browser is controlled, and some will say no. Ultron doesn't hide it.

**Checked against the real thing.** Zen 1.28b on Linux and Windows: playing the videos in 5 lesson tabs (15 seconds), closing tabs by name, all others and all, bringing them back, and half the screen. Its address bar can't be read, so the address now comes from the page itself:
2 seconds for 7 tabs instead of 14 (6.5 on GitHub's Windows machine). Pages that other programs open in Zen come in separate "Little Zen" windows, not tabs. Home Assistant 2026.12.4 with its demo devices: lights, heating, blinds, fans, music, locks and doors, and a wrong token.

**The island's sounds.** Mixed under 8 spoken requests, they changed no word that matters (14 of 16 exactly the same, the others "five" against "5"), and were never taken for speech.

## Gaps

No good source was found on screen-controlling assistants and hidden instructions, or comparing trees with counting for the next app.
