"""
FRIDAY - A simple desktop voice assistant with a modern, full-screen GUI.

Features:
    - Wake word "Friday" -> replies "Sir?" -> listens for one command
    - Opens Google / YouTube / GitHub / ChatGPT / Notepad / Calculator / VS Code
    - Plays / stops songs directly on Spotify (searches and plays on your
      active Spotify device - requires Spotify Premium)
    - Tells the time and date
    - Tells a random joke
    - Takes a screenshot (saved to a "screenshots" folder)
    - Takes a quick voice note and reads back your last note
    - Reports battery percentage / charging status
    - Opens File Explorer, locks the screen, minimizes all windows (Windows only)
    - "Ask <question>" gets answered by a small local AI model via Ollama
    - "Sleep" command exits the assistant
    - Full-screen dark GUI with a glowing orb that reacts to real sound volume
      (press ESC at any time to exit full screen / close the app)

Requirements (install with pip):
    pip install customtkinter SpeechRecognition edge-tts pygame pyaudio pyautogui psutil ollama spotipy

Note:
    - PyAudio is required both by SpeechRecognition (to hear commands) and by
      the built-in volume meter (to make the orb pulse with real sound).
      On Windows: pip install pyaudio
      On Mac:     brew install portaudio && pip install pyaudio
      On Linux:   sudo apt-get install portaudio19-dev && pip install pyaudio
    - "Lock the screen", "minimize everything", and "open file explorer" use
      Windows-specific commands and will not work on Mac/Linux as written.
    - The "ask" AI feature runs fully offline and free using Ollama:
        1. Install Ollama from https://ollama.com
        2. Pull a small model, e.g.:  ollama pull llama3.2:1b
        3. Make sure the Ollama app/service is running in the background
           (it usually starts automatically after install)
      No API key needed - it all runs locally on your machine.
    - Spotify playback requires a Spotify Premium account (the Web API
      cannot control playback on free accounts) and a Spotify app open
      and active on some device (phone, desktop app, or web player).
      Setup:
        1. Go to https://developer.spotify.com/dashboard and create an app
        2. Copy the Client ID and Client Secret
        3. In the app settings, add this Redirect URI:
               http://127.0.0.1:8888/callback
           (use 127.0.0.1, not "localhost" - Spotify now requires the
           literal loopback IP for non-HTTPS redirect URIs)
        4. Set these environment variables before running the script:
               SPOTIFY_CLIENT_ID=your-client-id
               SPOTIFY_CLIENT_SECRET=your-client-secret
               SPOTIFY_REDIRECT_URI=http://127.0.0.1:8888/callback
        5. The first time you run FRIDAY, a browser window will open
           asking you to log in and authorize the app. After that, it
           stays logged in using a cached token.
"""

import os
import threading
import asyncio
import webbrowser
import subprocess
import math
import time
import audioop
import random
import datetime
import ctypes

import customtkinter as ctk
import speech_recognition as sr
import edge_tts
import pygame
import pyaudio
import pyautogui
import psutil
import ollama
import spotipy
from spotipy.oauth2 import SpotifyOAuth


# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------

WAKE_WORD = "friday"
VOICE = "en-US-JennyNeural"          # Female edge-tts voice

SCREENSHOTS_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
NOTES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "friday_notes.txt")
TTS_TEMP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_friday_tts.mp3")

# Spotify config - reads credentials from environment variables (see setup notes above)
SPOTIFY_SCOPE = "user-modify-playback-state user-read-playback-state"

# Local AI ("ask Friday...") feature config - runs fully offline via Ollama
OLLAMA_MODEL = "llama3.2:1b"
AI_SYSTEM_PROMPT = (
    "You are FRIDAY, a helpful voice assistant. You are being asked a "
    "question out loud and your answer will be read aloud by text-to-speech. "
    "Keep answers short, natural, and conversational - 1 to 3 sentences. "
    "No markdown, no bullet points, no headers, just plain spoken sentences."
)

# A small set of canned jokes for the "tell me a joke" command
JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "I told my computer I needed a break, and now it won't stop sending me KitKats.",
    "Why did the developer go broke? Because he used up all his cache.",
    "There are 10 types of people in the world. Those who understand binary, and those who don't.",
    "Why do Java developers wear glasses? Because they don't see sharp.",
]

BG_COLOR = "#0d1117"          # Dark GitHub-like background
NEON_BLUE = "#00d4ff"
NEON_RED = "#ff003c"
NEON_CYAN = "#00ffe0"
TEXT_COLOR = "#c9d1d9"
SUBTEXT_COLOR = "#8b949e"

# Volume-meter tuning
MIC_CHUNK = 1024
MIC_RATE = 16000


# ---------------------------------------------------------------------------
# LIVE MICROPHONE VOLUME METER
# ---------------------------------------------------------------------------

class VolumeMeter:
    """
    Continuously reads the microphone in a background thread and keeps track
    of a normalized (0.0 - 1.0) volume level. The GUI reads `self.level`
    to make the orb react to real sound while listening.

    NOTE: This opens its own small PyAudio input stream that runs alongside
    SpeechRecognition's microphone use. On most systems this is fine, but if
    your OS/driver only allows one program to touch the mic at a time, this
    meter may fail silently and the orb will just fall back to its normal
    breathing animation.
    """

    def __init__(self):
        self._pa = pyaudio.PyAudio()
        self._stream = None
        self.level = 0.0
        self._running = False
        self._thread = None

    def start(self):
        if self._running:
            return
        try:
            self._stream = self._pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=MIC_RATE,
                input=True,
                frames_per_buffer=MIC_CHUNK,
            )
        except Exception as e:
            print(f"[VolumeMeter] Could not open mic stream: {e}")
            return

        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while self._running:
            try:
                data = self._stream.read(MIC_CHUNK, exception_on_overflow=False)
                rms = audioop.rms(data, 2)  # 2 bytes per sample (16-bit audio)
                # Normalize roughly into 0..1 (typical speech RMS ~ 200-4000)
                normalized = min(rms / 4000.0, 1.0)
                # Smooth it out so the orb doesn't jitter too sharply
                self.level = self.level * 0.6 + normalized * 0.4
            except Exception:
                self.level = 0.0
                time.sleep(0.05)

    def stop(self):
        self._running = False
        if self._stream:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# GUI CLASS
# ---------------------------------------------------------------------------

class FridayGUI(ctk.CTk):
    """The main full-screen window for the FRIDAY assistant."""

    def __init__(self):
        super().__init__()

        # --- Window setup: full screen ---
        self.title("F.R.I.D.A.Y.")
        self.configure(fg_color=BG_COLOR)
        self.attributes("-fullscreen", True)
        # ESC lets the user exit full screen / quit the app easily
        self.bind("<Escape>", lambda e: self.on_close())
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.screen_w = self.winfo_screenwidth()
        self.screen_h = self.winfo_screenheight()

        # --- State used by the pulsing/reactive orb animation ---
        self.orb_state = "idle"        # idle | listening | speaking
        self.pulse_step = 0            # increases every frame, drives the sine wave
        self.volume_meter = VolumeMeter()
        self.fake_speak_level = 0.0    # simulated reactive level while speaking

        # --- Layout container so everything stays centered on any screen size ---
        container = ctk.CTkFrame(self, fg_color=BG_COLOR)
        container.pack(expand=True, fill="both")

        # --- Title label ---
        title_label = ctk.CTkLabel(
            container,
            text="F.R.I.D.A.Y.",
            font=("Consolas", 40, "bold"),
            text_color=NEON_BLUE,
        )
        title_label.pack(pady=(50, 5))

        subtitle_label = ctk.CTkLabel(
            container,
            text="Personal Voice Assistant   |   Press ESC to quit",
            font=("Consolas", 14),
            text_color=SUBTEXT_COLOR,
        )
        subtitle_label.pack(pady=(0, 20))

        # --- Canvas that holds the glowing orb (sized relative to screen) ---
        orb_canvas_size = int(min(self.screen_w, self.screen_h) * 0.42)
        self.orb_canvas_size = orb_canvas_size
        self.canvas = ctk.CTkCanvas(
            container, width=orb_canvas_size, height=orb_canvas_size,
            bg=BG_COLOR, highlightthickness=0
        )
        self.canvas.pack(pady=10)

        # Pre-create the orb shapes (multiple layered ovals give a "glow" look)
        self.glow_outer = self.canvas.create_oval(0, 0, 0, 0, outline="", fill="")
        self.glow_mid = self.canvas.create_oval(0, 0, 0, 0, outline="", fill="")
        self.orb_core = self.canvas.create_oval(0, 0, 0, 0, outline="", fill="")

        # --- Status label ---
        self.status_label = ctk.CTkLabel(
            container,
            text="STATUS: Idle",
            font=("Consolas", 18, "bold"),
            text_color=NEON_BLUE,
        )
        self.status_label.pack(pady=(15, 20))

        # --- Conversation display frame ---
        convo_frame = ctk.CTkFrame(container, fg_color="#161b22", corner_radius=18)
        convo_frame.pack(padx=int(self.screen_w * 0.25), pady=5, fill="x")

        you_title = ctk.CTkLabel(
            convo_frame, text="YOU:", font=("Consolas", 14, "bold"),
            text_color=NEON_CYAN, anchor="w"
        )
        you_title.pack(fill="x", padx=20, pady=(18, 0))

        self.you_text = ctk.CTkLabel(
            convo_frame, text="...", font=("Consolas", 15),
            text_color=TEXT_COLOR, anchor="w", justify="left",
            wraplength=int(self.screen_w * 0.45)
        )
        self.you_text.pack(fill="x", padx=20, pady=(0, 12))

        friday_title = ctk.CTkLabel(
            convo_frame, text="FRIDAY:", font=("Consolas", 14, "bold"),
            text_color=NEON_RED, anchor="w"
        )
        friday_title.pack(fill="x", padx=20, pady=(5, 0))

        self.friday_text = ctk.CTkLabel(
            convo_frame, text="...", font=("Consolas", 15),
            text_color=TEXT_COLOR, anchor="w", justify="left",
            wraplength=int(self.screen_w * 0.45)
        )
        self.friday_text.pack(fill="x", padx=20, pady=(0, 18))

        # --- Start the live mic volume meter and the orb animation loop ---
        self.volume_meter.start()
        self.animate_orb()

    def on_close(self):
        """Cleanly stop background resources before closing the window."""
        self.volume_meter.stop()
        self.destroy()
        os._exit(0)  # force-exit so the background assistant thread also stops

    # -----------------------------------------------------------------
    # Thread-safe helpers the background assistant thread can call.
    # (We use `self.after(0, ...)` so GUI updates always happen on the
    #  main thread, keeping the GUI responsive.)
    # -----------------------------------------------------------------

    def set_status(self, state: str):
        """state: 'idle', 'listening', or 'speaking'"""
        self.after(0, self._set_status_ui, state)

    def _set_status_ui(self, state):
        self.orb_state = state
        self.status_label.configure(text=f"STATUS: {state.capitalize()}")

    def set_you_text(self, text: str):
        self.after(0, lambda: self.you_text.configure(text=text))

    def set_friday_text(self, text: str):
        self.after(0, lambda: self.friday_text.configure(text=text))

    # -----------------------------------------------------------------
    # Orb animation - reacts to real microphone volume while listening,
    # to a simulated "talking" pulse while speaking, and gently breathes
    # on its own while idle.
    # -----------------------------------------------------------------

    def animate_orb(self):
        """Called repeatedly via after() to animate the glowing orb."""
        self.pulse_step += 1

        size = self.orb_canvas_size
        cx, cy = size / 2, size / 2

        # Pick the color based on the current state
        if self.orb_state == "listening":
            color = NEON_CYAN
        elif self.orb_state == "speaking":
            color = NEON_RED
        else:
            color = NEON_BLUE

        # Base gentle breathing pulse (always present, slow while idle)
        speed = 0.06 if self.orb_state == "idle" else 0.18
        breathing = math.sin(self.pulse_step * speed)  # -1 .. 1

        # Sound-reactivity: how much extra "kick" the orb gets from audio
        if self.orb_state == "listening":
            # Real microphone volume (0.0 - 1.0), from the VolumeMeter thread
            sound_level = self.volume_meter.level
        elif self.orb_state == "speaking":
            # We can't easily tap FRIDAY's own TTS audio stream in real time,
            # so we fake a lively "talking" wobble using a fast random-walk.
            self.fake_speak_level += random.uniform(-0.15, 0.2)
            self.fake_speak_level = max(0.0, min(1.0, self.fake_speak_level))
            sound_level = self.fake_speak_level
        else:
            sound_level = 0.0

        base_radius = size * 0.13
        reactive_boost = sound_level * (size * 0.16)   # orb grows with sound
        breathing_boost = breathing * (size * 0.02)

        core_radius = base_radius + breathing_boost + reactive_boost
        mid_radius = core_radius + size * 0.08 + breathing_boost
        outer_radius = mid_radius + size * 0.08 + breathing_boost

        # Draw three layered circles to fake a soft glow effect
        self.canvas.coords(
            self.glow_outer,
            cx - outer_radius, cy - outer_radius,
            cx + outer_radius, cy + outer_radius,
        )
        self.canvas.itemconfig(self.glow_outer, fill=self._fade_color(color, 0.15), outline="")

        self.canvas.coords(
            self.glow_mid,
            cx - mid_radius, cy - mid_radius,
            cx + mid_radius, cy + mid_radius,
        )
        self.canvas.itemconfig(self.glow_mid, fill=self._fade_color(color, 0.35), outline="")

        self.canvas.coords(
            self.orb_core,
            cx - core_radius, cy - core_radius,
            cx + core_radius, cy + core_radius,
        )
        self.canvas.itemconfig(self.orb_core, fill=color, outline="")

        # Schedule the next frame (~30 FPS) - keeps the GUI smooth and responsive
        self.after(33, self.animate_orb)

    @staticmethod
    def _fade_color(hex_color: str, factor: float) -> str:
        """Blend a hex color toward the background color to fake transparency."""
        bg = tuple(int(BG_COLOR[i:i + 2], 16) for i in (1, 3, 5))
        fg = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
        blended = tuple(int(bg[i] + (fg[i] - bg[i]) * factor) for i in range(3))
        return "#%02x%02x%02x" % blended


# ---------------------------------------------------------------------------
# ASSISTANT LOGIC (runs in a background thread)
# ---------------------------------------------------------------------------

class FridayAssistant:
    """Handles speech recognition, text-to-speech, and command execution."""

    def __init__(self, gui: FridayGUI):
        self.gui = gui
        self.recognizer = sr.Recognizer()
        self.microphone = sr.Microphone()
        self.running = True

        # Initialize pygame mixer for music playback
        pygame.mixer.init()

        # Calibrate the microphone for ambient noise once at startup
        with self.microphone as source:
            self.recognizer.adjust_for_ambient_noise(source, duration=1)

        # Keeps track of the last voice note taken, so "read my notes" works
        # even within the same run without re-reading the file.
        self.last_note = None

        # Set up the Spotify client for the "play"/"stop music" commands.
        # Reads credentials from environment variables (see setup notes above).
        client_id = os.environ.get("SPOTIFY_CLIENT_ID")
        client_secret = os.environ.get("SPOTIFY_CLIENT_SECRET")
        redirect_uri = os.environ.get("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8888/callback")

        if client_id and client_secret:
            try:
                auth_manager = SpotifyOAuth(
                    client_id=client_id,
                    client_secret=client_secret,
                    redirect_uri=redirect_uri,
                    scope=SPOTIFY_SCOPE,
                )
                self.spotify = spotipy.Spotify(auth_manager=auth_manager)
            except Exception as e:
                print(f"[Spotify Setup Error] {e}")
                self.spotify = None
        else:
            self.spotify = None
            print("[FRIDAY] Warning: Spotify credentials not set - music commands will not work.")

    # -----------------------------------------------------------------
    # Speech helpers
    # -----------------------------------------------------------------

    def speak(self, text: str):
        """Convert text to speech using edge-tts and play it with pygame."""
        self.gui.set_status("speaking")
        self.gui.set_friday_text(text)

        try:
            # Generate the mp3 file using edge-tts (async library, so we
            # run it inside a fresh event loop on this background thread).
            asyncio.run(self._generate_speech(text))

            pygame.mixer.music.load(TTS_TEMP_FILE)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.1)
            pygame.mixer.music.unload()
        except Exception as e:
            print(f"[TTS Error] {e}")

        self.gui.set_status("idle")

    async def _generate_speech(self, text: str):
        communicate = edge_tts.Communicate(text, VOICE)
        await communicate.save(TTS_TEMP_FILE)

    def listen(self, timeout=None, phrase_time_limit=6):
        """Listen to the microphone once and return recognized text (or None)."""
        self.gui.set_status("listening")
        try:
            with self.microphone as source:
                audio = self.recognizer.listen(
                    source, timeout=timeout, phrase_time_limit=phrase_time_limit
                )
            text = self.recognizer.recognize_google(audio)
            text = text.lower().strip()
            self.gui.set_you_text(text)
            self.gui.set_status("idle")
            return text
        except sr.WaitTimeoutError:
            self.gui.set_status("idle")
            return None
        except sr.UnknownValueError:
            self.gui.set_status("idle")
            return None
        except sr.RequestError as e:
            print(f"[Speech Recognition Error] {e}")
            self.gui.set_status("idle")
            return None

    # -----------------------------------------------------------------
    # Command handling
    # -----------------------------------------------------------------

    def handle_command(self, command: str):
        """Match the recognized text to a supported command and execute it."""

        if any(word in command for word in ["open google"]):
            self.speak("Opening Google")
            webbrowser.open("https://www.google.com")

        elif any(word in command for word in ["open youtube"]):
            self.speak("Opening YouTube")
            webbrowser.open("https://www.youtube.com")

        elif any(word in command for word in ["open github"]):
            self.speak("Opening GitHub")
            webbrowser.open("https://www.github.com")

        elif any(word in command for word in ["open chat gpt", "open chatgpt"]):
            self.speak("Opening ChatGPT")
            webbrowser.open("https://chat.openai.com")

        elif "open notepad" in command:
            self.speak("Opening Notepad")
            self._open_app("notepad")

        elif "open calculator" in command:
            self.speak("Opening Calculator")
            self._open_app("calc")

        elif "open vs code" in command or "open visual studio code" in command:
            self.speak("Opening VS Code")
            self._open_app("code")

        elif "stop music" in command or "stop the music" in command:
            self.stop_music()

        elif "play" in command:
            song_query = command.replace("play", "").strip()
            self.play_song(song_query)

        elif "time" in command:
            self.tell_time()

        elif "date" in command or "today" in command:
            self.tell_date()

        elif "joke" in command:
            self.tell_joke()

        elif "screenshot" in command:
            self.take_screenshot()

        elif "take a note" in command or "note that" in command or "remember that" in command:
            self.take_note(command)

        elif "read my note" in command or "read my notes" in command or "what's my note" in command:
            self.read_last_note()

        elif "battery" in command:
            self.tell_battery()

        elif "open file explorer" in command or "open explorer" in command:
            self.speak("Opening File Explorer")
            self._open_app("explorer")

        elif "lock" in command and "screen" in command:
            self.speak("Locking the screen now.")
            self.lock_screen()

        elif "minimize" in command:
            self.speak("Minimizing everything.")
            self.minimize_all_windows()

        elif command.startswith("ask ") or command.startswith("ask, ") or command.startswith("hey ask "):
            question = command.split("ask", 1)[1].strip(" ,")
            self.ask_ai(question)

        elif "sleep" in command:
            self.speak("Goodbye, sir.")
            self.running = False

        else:
            self.speak("Sorry, I did not understand that command.")

    @staticmethod
    def _open_app(app_name: str):
        """Cross-platform-ish app opener for simple system apps."""
        try:
            subprocess.Popen(app_name, shell=True)
        except Exception as e:
            print(f"[App Open Error] {e}")

    # -----------------------------------------------------------------
    # Music playback (via Spotify)
    # -----------------------------------------------------------------

    def play_song(self, song_query: str):
        """Search Spotify for the song and play it on the user's active device."""
        if not self.spotify:
            self.speak("Spotify isn't set up. Please check your Spotify credentials.")
            return

        if not song_query:
            self.speak("What song would you like me to play?")
            return

        try:
            results = self.spotify.search(q=song_query, type="track", limit=1)
            tracks = results.get("tracks", {}).get("items", [])

            if not tracks:
                self.speak(f"I couldn't find {song_query} on Spotify.")
                return

            track = tracks[0]
            track_uri = track["uri"]
            track_name = track["name"]
            artist_name = track["artists"][0]["name"] if track["artists"] else ""

            self.spotify.start_playback(uris=[track_uri])
            self.speak(f"Playing {track_name} by {artist_name} on Spotify.")

        except spotipy.exceptions.SpotifyException as e:
            print(f"[Spotify Error] {e}")
            if "NO_ACTIVE_DEVICE" in str(e) or "Device not found" in str(e):
                self.speak("Please open Spotify on a device first, then ask me again.")
            elif "PREMIUM_REQUIRED" in str(e):
                self.speak("Playing songs needs a Spotify Premium account.")
            else:
                self.speak("Sorry, I couldn't play that on Spotify.")
        except Exception as e:
            print(f"[Spotify Error] {e}")
            self.speak("Sorry, something went wrong trying to play that.")

    def stop_music(self):
        if not self.spotify:
            self.speak("Spotify isn't set up. Please check your Spotify credentials.")
            return

        try:
            self.spotify.pause_playback()
            self.speak("Music stopped.")
        except spotipy.exceptions.SpotifyException as e:
            print(f"[Spotify Error] {e}")
            self.speak("There doesn't seem to be any music playing.")
        except Exception as e:
            print(f"[Spotify Error] {e}")
            self.speak("Sorry, I couldn't stop the music.")

    # -----------------------------------------------------------------
    # Extra features: time, date, jokes, screenshots, notes, battery,
    # and a few handy system shortcuts.
    # -----------------------------------------------------------------

    def tell_time(self):
        now = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
        self.speak(f"It's currently {now}.")

    def tell_date(self):
        today = datetime.datetime.now().strftime("%A, %B %d")
        self.speak(f"Today is {today}.")

    def tell_joke(self):
        joke = random.choice(JOKES)
        self.speak(joke)

    def take_screenshot(self):
        """Capture the screen and save it into a local 'screenshots' folder."""
        try:
            os.makedirs(SCREENSHOTS_FOLDER, exist_ok=True)
            filename = datetime.datetime.now().strftime("screenshot_%Y-%m-%d_%H-%M-%S.png")
            filepath = os.path.join(SCREENSHOTS_FOLDER, filename)
            screenshot = pyautogui.screenshot()
            screenshot.save(filepath)
            self.speak("Screenshot saved.")
        except Exception as e:
            print(f"[Screenshot Error] {e}")
            self.speak("Sorry, I could not take a screenshot.")

    def take_note(self, command: str):
        """Save whatever the user said (minus the trigger phrase) as a note."""
        note_text = command
        for trigger in ["take a note", "note that", "remember that"]:
            note_text = note_text.replace(trigger, "")
        note_text = note_text.strip(" ,.")

        if not note_text:
            self.speak("What would you like me to note down?")
            return

        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %I:%M %p")
        with open(NOTES_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{timestamp}] {note_text}\n")

        self.last_note = note_text
        self.speak("Got it, I've noted that down.")

    def read_last_note(self):
        """Read back the most recent note, whether from this session or the file."""
        note = self.last_note

        if note is None and os.path.exists(NOTES_FILE):
            with open(NOTES_FILE, "r", encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip()]
            if lines:
                # Strip the leading "[timestamp] " part for a cleaner read-back
                last_line = lines[-1]
                note = last_line.split("] ", 1)[-1] if "] " in last_line else last_line

        if note:
            self.speak(f"Your last note says: {note}")
        else:
            self.speak("You don't have any notes yet.")

    def tell_battery(self):
        """Report battery percentage and charging status (laptops only)."""
        battery = psutil.sensors_battery()
        if battery is None:
            self.speak("I couldn't find a battery on this device.")
            return

        percent = round(battery.percent)
        status = "charging" if battery.power_plugged else "not charging"
        self.speak(f"Battery is at {percent} percent, and it is {status}.")

    @staticmethod
    def lock_screen():
        """Lock the Windows workstation. (Windows only.)"""
        try:
            ctypes.windll.user32.LockWorkStation()
        except Exception as e:
            print(f"[Lock Screen Error] {e}")

    @staticmethod
    def minimize_all_windows():
        """Simulate the Windows+D shortcut to show the desktop. (Windows only.)"""
        try:
            pyautogui.hotkey("win", "d")
        except Exception as e:
            print(f"[Minimize Error] {e}")

    # -----------------------------------------------------------------
    # AI feature: answer general questions with a small local Ollama model
    # -----------------------------------------------------------------

    def ask_ai(self, question: str):
        """Send a question to a local Ollama model and speak back a short answer."""
        if not question:
            self.speak("What would you like to ask?")
            return

        # Let the user know FRIDAY is "thinking" while the model generates a reply
        self.gui.set_friday_text("Thinking...")

        try:
            response = ollama.chat(
                model=OLLAMA_MODEL,
                messages=[
                    {"role": "system", "content": AI_SYSTEM_PROMPT},
                    {"role": "user", "content": question},
                ],
            )
            answer = response["message"]["content"].strip()

            if not answer:
                answer = "I didn't get a clear answer for that, sorry."

        except Exception as e:
            print(f"[AI Error] {e}")
            answer = "Sorry, I can't reach my local AI model right now. Is Ollama running?"

        self.speak(answer)

    # -----------------------------------------------------------------
    # Main loop: wait for wake word -> greet -> listen for one command
    # -----------------------------------------------------------------

    def run(self):
        self.speak("FRIDAY is online.")

        while self.running:
            heard = self.listen(timeout=5, phrase_time_limit=4)

            if heard and WAKE_WORD in heard:
                self.speak("Sir?")

                command = self.listen(timeout=6, phrase_time_limit=6)
                if command:
                    self.handle_command(command)
                else:
                    self.speak("I did not catch that.")

        # Clean up the temp tts file on exit
        if os.path.exists(TTS_TEMP_FILE):
            try:
                os.remove(TTS_TEMP_FILE)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------

def main():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    gui = FridayGUI()
    assistant = FridayAssistant(gui)

    # Run the voice assistant loop in a background thread so the
    # CustomTkinter GUI (main thread) stays smooth and responsive.
    assistant_thread = threading.Thread(target=assistant.run, daemon=True)
    assistant_thread.start()

    gui.mainloop()


if __name__ == "__main__":
    main()