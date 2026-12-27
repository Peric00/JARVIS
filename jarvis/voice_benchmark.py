"""Generate local Swedish samples and benchmark real Whisper inference."""

import argparse
from pathlib import Path
from time import perf_counter
import wave

from jarvis.voice_services import LOCAL, SpeechServices, model_path


EXAMPLES = (
    "Hej! Kan du påminna mig om mötet på torsdag efter lunch?",
    "Jag tänkte ta tåget till Göteborg i morgon. Vilken tid behöver jag gå hemifrån?",
)


def try_voices(output):
    speech = SpeechServices()
    inputs = []
    for voice in ("Björn", "Nils", "Lars", "Viktor"):
        speech.voice = voice
        for index, example in enumerate(EXAMPLES, start=1):
            started = perf_counter()
            try:
                audio = speech.synthesize_kokoro(example)
            except Exception as error:
                print(f"{voice}: {type(error).__name__}: {error}", flush=True)
                break
            elapsed = perf_counter() - started
            path = output / f"{voice}-{index}.wav"
            path.write_bytes(audio)
            inputs.append(path)
            with wave.open(str(path)) as wav:
                duration = wav.getnframes() / wav.getframerate()
            print(f"{path.name}: {elapsed:.3f} s syntes, {duration:.2f} s ljud", flush=True)
    if not inputs:
        raise SystemExit("Inget Kokoro-prov kunde genereras.")
    return inputs


def compare_models(inputs):
    for name in ("base", "small"):
        speech = SpeechServices(model_path(name))
        for index, path in enumerate(inputs):
            audio = path.read_bytes()
            started = perf_counter()
            transcript = speech.transcribe(audio)
            elapsed = perf_counter() - started
            state = "kall" if index == 0 else "varm"
            print(f"{name}, {state}, {path.name}: {elapsed:.3f} s. {transcript}", flush=True)
            if not transcript:
                raise SystemExit("Ingen transkription för provet.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav", nargs="*", type=Path, help="Egna svenska WAV-prov")
    args = parser.parse_args()
    if args.wav:
        compare_models(args.wav)
        return
    output = LOCAL / "voice-samples"
    output.mkdir(parents=True, exist_ok=True)
    compare_models(try_voices(output))


if __name__ == "__main__":
    main()
