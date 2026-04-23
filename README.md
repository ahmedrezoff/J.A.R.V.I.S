<div align="center">

# 🤖 J.A.R.V.I.S

### Just A Rather Very Intelligent System

_A fully local, voice-activated AI assistant for Windows — built from scratch._

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![Groq](https://img.shields.io/badge/Powered_by-Groq_LPU-F55036?style=for-the-badge)
![Status](https://img.shields.io/badge/Status-Active-brightgreen?style=for-the-badge)

</div>

---

## What Is This?

JARVIS listens passively for a wake word ("Hey Jarvis"), records your voice, transcribes it, passes it to an LLM, and either executes a Windows command or speaks a response — all hands-free.

This isn't a tutorial project or a wrapper around someone else's demo. Every module was written, tested, and debugged manually. The architecture evolved through real problems: thread races, microphone conflicts, PyAudio stream corruption, async/thread bridging — and fixes for all of them are baked into the code.

---

## Architecture

┌─────────────────────────────────────────────────────────┐
│ main.py │
│ │
│ [Daemon Thread] [Async Event Loop] │
│ wake-word-listener ───▶ queue.Queue ───▶ handle │
│ (openwakeword loop) (bridge) activation│
└─────────────────────────────────────────────────────────┘
│ │
audio_engine.py llm_handler.py
├── PyAudio stream └── Groq LLaMA 3.1
├── openwakeword model │
├── SpeechRecognition executor.py
├── Groq Whisper API └── Safe CMD runner
└── edge-tts (async TTS) (blacklist +
no shell=True)

---

## Features

- **Passive wake word detection** — "Hey Jarvis", always-on, near-zero CPU
- **Real-time speech-to-text** — Groq Whisper (fastest inference available)
- **LLM command parsing** — LLaMA 3.1 translates intent → Windows CMD
- **Safe execution engine** — keyword blacklist, no shell=True, timeout protection
- **Non-blocking async TTS** — edge-tts with self-muting (assistant can't re-trigger itself)
- **Single-thread wake loop** — no zombie threads, no stream conflicts

---

## Tech Stack

| Layer     | Library           | Purpose                        |
| --------- | ----------------- | ------------------------------ |
| Wake Word | openwakeword      | Passive "Hey Jarvis" detection |
| Audio I/O | pyaudio           | Raw PCM stream at 16 kHz       |
| Recording | SpeechRecognition | Capture post-trigger audio     |
| STT       | groq (Whisper)    | Cloud transcription, ~200ms    |
| LLM       | groq (LLaMA 3.1)  | Natural language → command     |
| TTS       | edge-tts          | Neural voice synthesis         |
| Playback  | pydub             | MP3 decode + playback          |

---

## Setup

### Prerequisites

- Windows 10/11
- Python 3.11+
- A Groq API key (free tier is plenty)
- A working microphone

### Install

# Clone the repo

git clone https://github.com/ahmedrezoff/J.A.R.V.I.S.git
cd J.A.R.V.I.S

# Create and activate virtual environment

python -m venv venv
venv\Scripts\activate

# Install dependencies

pip install -r requirements.txt

### Configure

# Copy the example env file

copy .env.example .env

# Open .env and paste your Groq API key

GROQ_API_KEY=your_key_here

### Find Your Microphone ID

python mic_check.py

Open audio_engine.py and set \_MIC_DEVICE_INDEX to the correct ID from the output.

### Run

# Option A — double-click

Wake_Jarvis.bat

# Option B — terminal

python main.py

Say **"Hey Jarvis"** and give it a command, e.g.:

- "What processes are running?"
- "Open Notepad"
- "What's my IP address?"

---

## Project Structure

Jarvis_Project/
├── main.py # Orchestrator — async loop + wake-word bridge
├── audio_engine.py # All audio I/O (wake, record, transcribe, TTS)
├── llm_handler.py # Groq LLaMA — intent parsing → command + speech
├── executor.py # Safe Windows command execution
├── mic_check.py # Utility: list available microphone device IDs
├── volume_test.py # Utility: visual volume meter for mic calibration
├── echo_test.py # Utility: record and play back to verify mic
├── Wake_Jarvis.bat # One-click launcher
├── requirements.txt # All Python dependencies
├── .env.example # Template — copy to .env and fill in your key
└── .gitignore

---

## Security

The executor.py module runs zero commands with shell=True. Every command goes through:

1. A length cap (512 chars)
2. A keyword blacklist (del, format, powershell, shutdown, reg, etc.)
3. Optional strict whitelist mode
4. subprocess.Popen with captured stdout/stderr and a 15 s timeout

JARVIS will never silently execute something destructive.

---

## Requirements

pyaudio
openwakeword
numpy
SpeechRecognition
groq
edge-tts
pydub
python-dotenv

_(Full pinned versions in requirements.txt)_

---

## Known Limitations

- Windows only (TTS fallback uses start; PyAudio device IDs are Windows-specific)
- Requires an active internet connection for Groq API calls
- hey_jarvis wake word model has occasional false positives in loud environments — raise detection_threshold in audio_engine.py if needed

---

## About

Built by **Ahmed**, CS student (4th semester), curious about what software can actually do when you wire the pieces together yourself.

This project started as a weekend experiment and turned into a real thing through a lot of debugging, reading documentation at 2am, and refusing to use a boilerplate.

Extremely annoying to do alone lmao but when it worked, it was all so worth it 😛
