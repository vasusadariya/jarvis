# Jarvis

A personal voice assistant for macOS, in the spirit of Iron Man's JARVIS.

"Hey Jarvis" -> your question -> spoken answer. Wake word, speech-to-text and voice run on the Mac. Only the text of the conversation goes to the LLM.

## Setup (macOS, Apple Silicon)

```bash
brew install python@3.12
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then add GEMINI_API_KEY
python -m jarvis.download     # about 280 MB
python -m jarvis --check
python -m jarvis
```

`python -m jarvis --text` lets you type instead of talk.

## Say

- He listens all the time. Say "Jarvis" at the start or end of a sentence: "Jarvis, open Notes", "are you there, Jarvis?"
- After an answer you have 6 seconds to reply without his name.
- "Hey Jarvis" while he is speaking interrupts him.
- "Never mind" or "thank you" ends the conversation. "Goodbye" quits.
- His quick lines are in `banter.toml`. Add your own.

Double-click `start-jarvis.command` to start him. Add it to System Settings > General > Login Items to start him with the Mac.

## What he can do

- Open apps: "open Chrome"
- Close apps: "close Notes", "close everything except Chrome". He asks first for browsers, editors, terminals and call apps, never force-quits, and will not close the terminal he runs in.
- Remember: "remember that my review is on Friday", "when is my review?", "forget that", "what do you know about me?"
- Remind: "remind me at 8 PM to call Mum", "set a timer for 10 minutes", "remind me every weekday at 9 to apply for jobs", "what are my reminders?", "cancel the call one". He speaks them aloud and shows a notification. Missed ones are announced when he next starts.
- Morning briefing: "good morning, Jarvis" before noon, or "brief me" at any time. Date, weather, events, reminders and a low battery warning.
- Calendar: "what's on my calendar tomorrow?", "am I free on Friday?", "add a project review on Friday at 3 PM" (opens a filled-in page, you press Save)
- Look at your screen: "what's this error?", "explain this diagram", "what am I looking at?"
- Browse: "open GitHub, Gmail and LinkedIn", "search Amazon for a keyboard", "switch to the GitHub tab", "close this tab", "go back", "scroll down", "pause the video"
- Read and click pages: "summarise this page", "click on the docs link". Buttons, and links such as Buy or Log out, always need your yes.
- Volume: "volume to 30", "louder", "mute"
- Battery: "how much battery is left?"
- Weather: "will it rain tomorrow?" (home city is set in `config.toml`)
- Type: "type hello world in Notes", "write a reply saying I'll join at 5", "put Project review in the subject", "search this site for headphones". He writes and you press Send. He refuses password, code and card fields, and terminals.

- Look things up: "who won the match last night?", "what is the price of gold today?"
- Research in the background: "research the best laptops under 60,000 and tell me when you're done", "how is the research going?", "open the report". He plans several searches, reads the results and speaks up when he has an answer. Reports are saved in `data/reports`, which git ignores. It uses the web search built into Groq, or Tavily if `TAVILY_API_KEY` is set.
- Projects: "open my JobRadar project", "where did I leave off?", "note that the login page needs testing", "what's pending?", "list my projects". He finds git projects in your home folder, up to four folders deep, and only reads them. Project names, branch names, commit messages and notes go to the LLM; file names and code do not.
- Protocols: "work mode", "initiate clean slate", or make one: "create a protocol called coding that opens VS Code and GitHub". Defaults are in `protocols.toml`.
- Speak up unasked: low battery, an event within ten minutes, full memory, very late or very long work. "Don't disturb me for an hour" stops it. On a Zoom call he sends a notification instead. Turn it off with `[watch]` and `enabled = false` in `config.toml`.

He cannot delete your files, send messages or run terminal commands.

## Why he is quick

- Everyday requests ("open Chrome", "volume to 40", "will it rain?") are understood on the Mac, in `reflexes.py`, without an AI model.
- He looks at what you said after 0.3 seconds of silence. A clearly finished sentence is answered at once, and one that trails off ("open Notes and...") gets more time.
- He starts on the likely answer while making sure you have finished, and if the first AI model is slow, asks a second one and uses whichever answers first.
- He starts speaking at the first clause, and lines he says often are kept ready.

The terminal and the display show how long each answer took.

## Settings

Voices: set `engine` under `[voice]` to `piper`, `miro`, `southern`, `supertonic` (with `speaker` 0 to 9), `kokoro` or `mac`, then run `python -m jarvis.download`. `room = false` removes the slight echo.

Everything is in `config.toml`: voice, wake sensitivity, and the list of LLMs tried in order. Any OpenAI-compatible API works as a new `[[brain.models]]` entry. After changing `voice.engine` or `ears.whisper`, run `python -m jarvis.download` again.

## Memory

He saves only what you ask him to, in `data/memory.db` on your Mac, which git ignores. `python -m jarvis --memory` lists it and `python -m jarvis --forget-all` erases it. Notes that share words with your question, or that he looks up, are sent to the LLM with it.

## Calendar

In Google Calendar on a computer, open Settings, pick your calendar, choose Integrate calendar, and copy "Secret address in iCal format" into `GOOGLE_CALENDAR_ICS` in `.env`. It gives read access to that calendar, so treat it like a password. Jarvis reads events aloud himself and never sends them to an AI model. New events you dictate do go through the model.

## Display

A window opens with him. Press `f` or double-click for full screen. "Hide your display" and "show your display" work too. `python -m jarvis --no-hud` runs without it, and opening `hud/index.html` directly plays a demo.

Nothing on it is decoration. The outer dial is today as a 24 hour clock, with a pointer for now and a dot for each reminder. The next rings are battery and memory, the lit inner segments are processor load, and the rays are voices. Forecasts, calendars and warnings take over the middle when they matter, and warnings turn everything amber.

## Screen and browser permissions

- Screen: System Settings > Privacy & Security > Screen Recording, turn on your terminal, restart it.
- Tabs: click Allow when macOS asks whether the terminal may control Google Chrome.
- Typing in Mac apps: System Settings > Privacy & Security > Accessibility, turn on your terminal.
- Reading, clicking, typing and scrolling pages: in Chrome, View > Developer > Allow JavaScript from Apple Events.

He takes one picture per question, sends it to Gemini and keeps no file. Incognito windows are never listed, read or controlled, but a picture shows whatever is visible.

## Privacy

While he listens, speech is transcribed on the Mac. Sentences that are not for him are dropped at once: not shown, saved or sent. To go back to the wake word only, put `always_listen = false` under `[ears]` in `config.toml`.

Google uses free-tier Gemini content to improve its products. Do not tell him passwords or private information. API keys live in `.env`, which git ignores.

## Files

`ears.py` mic, wake word, speech-to-text | `reminders.py` reminders and timers | `agenda.py` calendar | `briefing.py` morning briefing | `screen.py` screen pictures | `chrome.py` tabs and pages | `keyboard.py` typing | `reflexes.py` instant requests | `replies.py` wording of results | `watch.py` speaking up | `protocols.py` routines | `projects.py` code projects | `research.py` web search and research | `hud.py` and `hud/` display | `banter.py` quick lines | `brain.py` LLMs and fallback | `voice.py` text-to-speech | `tools.py` Mac actions | `memory.py` saved notes | `app.py` conversation loop

Tests: `pip install pytest && python -m pytest`

Weather data by [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).

The pretrained "Hey Jarvis" wake word model is licensed for non-commercial use.
