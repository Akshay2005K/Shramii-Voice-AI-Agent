"""The free voices built into Windows, turned into phone audio.

English uses the desktop voice, unless PHONE_ENGLISH_VOICE names another, such as Heera. Hindi uses a
voice that is installed separately. Only the newer Windows speech engine can see those. Each voice keeps
one Windows PowerShell open, so replies start quickly.

Run `python -m backend.voice` to list the installed voices and hear one Hindi sentence, or
`python -m backend.voice Heera` to hear another voice in English.
"""
import base64
import io
import os
import re
import subprocess
import sys
import wave

import numpy as np

RATE = 8000  # Exotel sends and expects 8 kHz, 16-bit, mono audio.
INSTALL = ("Install a Hindi voice: press Windows + Ctrl + N, choose Add legacy voices, then Add voices, "
           "and pick Hindi (India). Then restart the phone program.")

# Reads one line of text at a time and answers with one line of base64 audio.
ENGLISH = """
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(8000,
  [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
while ($null -ne ($line = [Console]::In.ReadLine())) {
  $sound = New-Object System.IO.MemoryStream
  $voice.SetOutputToAudioStream($sound, $format); $voice.Speak($line); $voice.SetOutputToNull()
  [Console]::Out.WriteLine([Convert]::ToBase64String($sound.ToArray()))
}
"""

# First answers with the installed voices. The text arrives as base64, because a Windows console
# would garble Hindi letters. WANTED is replaced by the voice names to try, in order. The engine works in the background, so wait for each sentence.
NEWER = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
$voices = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices
[Console]::Out.WriteLine((($voices | ForEach-Object { $_.DisplayName + ' ' + $_.Language }) -join '; '))
foreach ($name in WANTED) {
  if (-not $chosen) { $chosen = $voices | Where-Object { ($_.DisplayName + ' ' + $_.Language) -match $name } | Select-Object -First 1 }
}
if (-not $chosen) { exit }
$voice = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$voice.Voice = $chosen
$wait = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$wait = $wait.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
while ($null -ne ($line = [Console]::In.ReadLine())) {
  $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line))
  $task = $wait.Invoke($null, @($voice.SynthesizeTextToStreamAsync($text)))
  $task.Wait()
  $sound = New-Object System.IO.MemoryStream
  [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result.GetInputStreamAt(0)).CopyTo($sound)
  [Console]::Out.WriteLine([Convert]::ToBase64String($sound.ToArray()))
}
"""


# For the check: everything Windows knows about its voices, from both engines and the registry.
LIST = """
[Console]::Out.WriteLine('Windows PowerShell ' + $PSVersionTable.PSVersion + ', Windows ' + [Environment]::OSVersion.Version)
function Show($name, $find) {
  try { $found = @(& $find) -join '; '; if (-not $found) { $found = 'none' } }
  catch { $found = 'ERROR ' + $_.Exception.Message }
  [Console]::Out.WriteLine($name + ': ' + $found)
}
Show 'Newer engine' {
  $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
  [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | ForEach-Object { $_.DisplayName + ' ' + $_.Language } }
Show 'Desktop engine' {
  Add-Type -AssemblyName System.Speech
  (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |
    ForEach-Object { $_.VoiceInfo.Name + ' ' + $_.VoiceInfo.Culture } }
foreach ($place in 'HKLM:\\SOFTWARE\\Microsoft\\Speech_OneCore', 'HKCU:\\SOFTWARE\\Microsoft\\Speech_OneCore') {
  Show $place { Get-ChildItem ($place + '\\Voices\\Tokens') -ErrorAction SilentlyContinue | ForEach-Object { $_.PSChildName } } }
"""


def powershell(script: str) -> list[str]:
    """Always Windows PowerShell 5.1. The newer PowerShell 7 can't use the Windows speech engine this way."""
    path = os.path.join(os.getenv("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    quiet = "$ProgressPreference = 'SilentlyContinue'\n"
    return [path if os.path.exists(path) else "powershell", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text",
            "-EncodedCommand", base64.b64encode((quiet + script).encode("utf-16-le")).decode()]


class NoVoice(RuntimeError):
    """The wanted voice isn't installed."""


class WindowsVoice:
    script = ENGLISH

    def __init__(self, errors=subprocess.DEVNULL):
        self.process = subprocess.Popen(
            powershell(self.script), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
            text=True, errors="replace")

    def ask(self, line: str) -> bytes:
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        audio = base64.b64decode(self.process.stdout.readline())
        if not audio:
            raise RuntimeError("The Windows voice returned no audio")
        return audio

    def say(self, text: str) -> bytes:
        return self.ask(text)


class NewerVoice(WindowsVoice):
    """A voice from the newer engine, chosen by name or language code."""

    def __init__(self, *wanted: str, errors=subprocess.DEVNULL):
        if not all(re.fullmatch(r"[A-Za-z-]+", name) for name in wanted):
            raise ValueError("Use only the voice's first name, such as Heera")
        self.script = NEWER.replace("WANTED", ", ".join(f"'{name}'" for name in wanted))
        super().__init__(errors)
        self.installed = self.process.stdout.readline().strip()
        if not self.installed:
            raise RuntimeError("The Windows speech engine didn't start")
        if not any(name.casefold() in self.installed.casefold() for name in wanted):
            raise NoVoice(f"{wanted[0]} isn't installed")

    def say(self, text: str) -> bytes:
        return phone_audio(self.ask(base64.b64encode(text.encode("utf8")).decode()))


def hindi_voice(errors=subprocess.DEVNULL) -> NewerVoice:
    """Hemant if he is installed, because the Hindi replies are written for a man's voice."""
    try:
        return NewerVoice("Hemant", "hi-IN", errors=errors)
    except NoVoice:
        raise NoVoice(INSTALL) from None


def english_voice(name: str = "") -> WindowsVoice:
    """The named voice, or the desktop voice."""
    return NewerVoice(name) if name else WindowsVoice()


def phone_audio(recording: bytes) -> bytes:
    """Convert a WAV recording to the phone's 8 kHz. Remove higher sounds first, or they turn into noise."""
    with wave.open(io.BytesIO(recording)) as sound:
        rate, channels = sound.getframerate(), sound.getnchannels()
        if sound.getsampwidth() != 2:
            raise RuntimeError("Unexpected voice format")
        samples = np.frombuffer(sound.readframes(sound.getnframes()), "<i2").reshape(-1, channels).mean(axis=1)
    if rate > RATE:
        cut = 0.9 * RATE / rate
        at = np.arange(-32, 33)
        samples = np.convolve(samples, cut * np.sinc(cut * at) * np.hamming(65), mode="same")
    times = np.arange(len(samples) * RATE // rate) * rate / RATE
    return np.clip(np.interp(times, np.arange(len(samples)), samples), -32768, 32767).astype("<i2").tobytes()


def check(name: str = ""):
    """Prove a voice on this computer. Nothing is sent anywhere."""
    import tempfile
    import winsound
    from pathlib import Path

    subprocess.run(powershell(LIST), check=False)
    try:
        voice = NewerVoice(name, errors=None) if name else hindi_voice(errors=None)  # Show PowerShell's errors.
        audio = voice.say("Your visit is confirmed for tomorrow, 4 PM to 6 PM. The inspection fee is 199 rupees." if name
                          else "नमस्ते! मैं डोरस्टेप ए आई हूँ। आपकी विज़िट कल शाम 4 बजे से 6 बजे तक है। पुष्टि के लिए 1 दबाएँ।")
    except NoVoice as error:
        sys.exit(f"\nThe speech engine works, but the voice is missing. {error}")
    except Exception as error:
        sys.exit(f"\nThe speech engine failed: {error}. Any messages above say why.")
    path = Path(tempfile.gettempdir()) / "doorstepai-voice.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(audio)
    print(f"\nPlaying {len(audio) / 2 / RATE:.1f} seconds at phone quality. Saved as {path}")
    winsound.PlaySound(str(path), winsound.SND_FILENAME)
    print("The voice works.")


if __name__ == "__main__":
    check(*sys.argv[1:2])
