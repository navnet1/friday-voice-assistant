<img width="1920" height="1080" alt="Screenshot 2026-07-26 013259" src="https://github.com/user-attachments/assets/f269c41c-ee55-4454-a909-835d27b3e882" />
# F.R.I.D.A.Y.

A Python-based desktop voice assistant with a full-screen, glowing GUI. Activated by a wake word, it can open applications, control Spotify playback, answer questions via a local offline AI model, and handle a set of everyday utility commands.

## Features

- Wake-word activation ("Friday")
- Opens common apps and websites (Google, YouTube, GitHub, ChatGPT, Notepad, Calculator, VS Code)
- Spotify playback control
- Offline AI Q&A powered by [Ollama](https://ollama.com)
- Time, date, jokes, screenshots, voice notes, battery status
- System shortcuts: lock screen, minimize windows, open File Explorer (Windows)
- Full-screen UI with a sound-reactive glowing orb

## Tech Stack

Python · CustomTkinter · SpeechRecognition · edge-tts · pygame · Spotipy · Ollama · PyAudio

## Setup

```bash
git clone https://github.com/your-username/friday-voice-assistant.git
cd friday-voice-assistant

python -m venv venv
venv\Scripts\activate      # Windows
# source venv/bin/activate  # macOS/Linux

pip install -r requirements.txt
```

### AI (Ollama)
```bash
ollama pull llama3.2:1b
```

### Spotify
1. Create an app at the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard)
2. Add redirect URI: `http://127.0.0.1:8888/callback`
3. Set environment variables:
   ```
   SPOTIFY_CLIENT_ID=your-client-id
   SPOTIFY_CLIENT_SECRET=your-client-secret
   SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
   ```
   Requires Spotify Premium and an active device.

### Run
```bash
python friday.py
```
Press `ESC` to quit.

## Commands

Say **"Friday"**, wait for **"Sir?"**, then say a command:

- "Open Google / YouTube / GitHub / ChatGPT"
- "Open Notepad / Calculator / VS Code"
- "Play [song name]" / "Stop music"
- "What's the time?" / "What's the date?"
- "Tell me a joke"
- "Take a screenshot"
- "Take a note [text]" / "Read my notes"
- "What's my battery?"
- "Lock the screen" / "Minimize everything" / "Open file explorer"
- "Ask [question]"
- "Sleep"

## License

MIT
