"""Makes the short sounds in src/sounds. Usage: python make_sounds.py"""
import math, os, struct, wave
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "sounds")
os.makedirs(out, exist_ok=True)
RATE = 44100
# (start, length, frequency, shape) - each event has its own melody
SOUNDS = {
    "connected": [(0, .16, 587, 0), (.13, .32, 880, 0)],                                  # two notes up
    "downloaded": [(0, .18, 1047, 0), (.13, .18, 784, 0), (.26, .5, 523, 0)],             # three down to rest
    "uploaded": [(0, .18, 523, 0), (.13, .18, 784, 0), (.26, .5, 1047, 0)],               # three up
    "failed": [(0, .22, 233, 1), (.27, .22, 233, 1), (.54, .5, 175, 1)],                  # low buzzes
}
for name, notes in SOUNDS.items():
    size = int(RATE * (max(s + n for s, n, *_ in notes) + .05))
    mix = [0.0] * size
    for start, length, freq, buzz in notes:
        for i in range(int(length * RATE)):
            t = i / RATE
            volume = min(1, t / .008) * math.exp(-t * (3 if buzz else 7)) * min(1, (length - t) / .03)
            tones = ((1, 1), (2, .5), (3, .45), (5, .25)) if buzz else ((1, 1), (2, .3), (3, .1))
            mix[int(start * RATE) + i] += volume * sum(a * math.sin(2 * math.pi * freq * k * t) for k, a in tones)
    peak = max(map(abs, mix))
    with wave.open(os.path.join(out, name + ".wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(v / peak * 17000)) for v in mix))
