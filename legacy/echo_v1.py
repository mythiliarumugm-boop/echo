"""
E.C.H.O. - Enhanced Computer Help Operator
Version 1: listens to your voice, understands simple commands, and talks back.
"""

import datetime
import os
import random
import webbrowser

import numpy as np
import pyttsx3
import sounddevice as sd
import speech_recognition as sr

ASSISTANT_NAME = "Echo"
SAMPLE_RATE = 16000  # 16,000 audio samples per second is plenty for speech


# ---------------------------------------------------------------------------
# 1. SPEAKING  (text -> voice)
# ---------------------------------------------------------------------------
def speak(text):
    """Print the text and say it out loud."""
    print(f"{ASSISTANT_NAME}: {text}")
    engine = pyttsx3.init()          # a fresh engine each time avoids a Windows freeze bug
    engine.setProperty("rate", 175)  # speaking speed
    engine.say(text)
    engine.runAndWait()
    engine.stop()


# ---------------------------------------------------------------------------
# 2. LISTENING  (voice -> text)
# ---------------------------------------------------------------------------
def record_until_silence(max_wait=6, max_length=10, silence_after=1.0):
    """
    Record from the microphone.
    Starts saving when you begin talking and stops after you've been quiet
    for `silence_after` seconds. Returns raw audio bytes, or None if you
    didn't say anything within `max_wait` seconds.
    """
    chunk_seconds = 0.1
    chunk_size = int(SAMPLE_RATE * chunk_seconds)
    chunks = []
    started = False
    quiet_time = 0.0
    waited = 0.0

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16") as stream:
        # Listen to the room for half a second to learn how loud "silence" is.
        background = [np.abs(stream.read(chunk_size)[0]).mean() for _ in range(5)]
        threshold = max(np.mean(background) * 2.5, 300)

        print("(listening...)")
        while True:
            data, _ = stream.read(chunk_size)
            loudness = np.abs(data).mean()

            if loudness > threshold:
                started = True
                quiet_time = 0.0
            elif started:
                quiet_time += chunk_seconds
            else:
                waited += chunk_seconds
                if waited >= max_wait:
                    return None  # nobody spoke

            if started:
                chunks.append(data.copy())
                if quiet_time >= silence_after or len(chunks) * chunk_seconds >= max_length:
                    break

    return np.concatenate(chunks).tobytes()


def listen():
    """Record your voice and turn it into lowercase text. Returns '' if nothing understood."""
    audio_bytes = record_until_silence()
    if audio_bytes is None:
        return ""

    audio = sr.AudioData(audio_bytes, SAMPLE_RATE, 2)  # 2 bytes per sample (int16)
    recognizer = sr.Recognizer()
    try:
        text = recognizer.recognize_google(audio)  # free Google speech service, needs internet
        print(f"You: {text}")
        return text.lower()
    except sr.UnknownValueError:
        return ""
    except sr.RequestError:
        speak("I can't reach the speech service. Please check your internet connection.")
        return ""


# ---------------------------------------------------------------------------
# 3. THINKING  (text -> action)
# ---------------------------------------------------------------------------
JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "I told my computer I needed a break. It said: no problem, I'll go to sleep.",
    "Why did the Python programmer wear glasses? Because they couldn't C.",
]


def greeting():
    hour = datetime.datetime.now().hour
    if hour < 12:
        return "Good morning"
    if hour < 17:
        return "Good afternoon"
    return "Good evening"


def handle(command):
    """Decide what to do with a command. Returns False when it's time to quit."""
    if not command:
        speak("Sorry, I didn't catch that.")

    elif any(word in command for word in ["bye", "exit", "quit", "stop", "goodbye"]):
        speak("Goodbye. Shutting down.")
        return False

    elif "time" in command:
        now = datetime.datetime.now().strftime("%I:%M %p")
        speak(f"It is {now}.")

    elif "date" in command or "day" in command:
        today = datetime.datetime.now().strftime("%A, %B %d, %Y")
        speak(f"Today is {today}.")

    elif "your name" in command or "who are you" in command:
        speak("I am Echo, your Enhanced Computer Help Operator.")

    elif any(word in command.split() for word in ["hello", "hi", "hey"]):
        speak(f"{greeting()}! How can I help?")

    elif "search" in command:
        query = command.split("search", 1)[1].replace("google", "").replace("for", "", 1).strip()
        if query:
            speak(f"Searching Google for {query}.")
            webbrowser.open(f"https://www.google.com/search?q={query.replace(' ', '+')}")
        else:
            speak("What should I search for?")

    elif "open youtube" in command:
        speak("Opening YouTube.")
        webbrowser.open("https://www.youtube.com")

    elif "open google" in command:
        speak("Opening Google.")
        webbrowser.open("https://www.google.com")

    elif "open notepad" in command:
        speak("Opening Notepad.")
        os.startfile("notepad.exe")

    elif "open calculator" in command:
        speak("Opening Calculator.")
        os.startfile("calc.exe")

    elif "joke" in command:
        speak(random.choice(JOKES))

    else:
        speak("I don't know how to do that yet, but I'm learning.")

    return True


# ---------------------------------------------------------------------------
# 4. MAIN LOOP
# ---------------------------------------------------------------------------
def main():
    speak(f"{greeting()}. Echo is online. How can I help you?")
    running = True
    while running:
        try:
            command = listen()
            running = handle(command)
        except KeyboardInterrupt:  # Ctrl+C
            speak("Goodbye.")
            break


if __name__ == "__main__":
    main()
