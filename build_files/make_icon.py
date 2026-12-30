"""Draws app.ico: two arrows on a blue square, in several sizes."""
import struct, sys, io
import wx
app = wx.App()
images = []
for n in (16, 24, 32, 48, 64, 256):
    img = wx.Image(n, n); img.InitAlpha()
    for y in range(n):
        for x in range(n):
            u, v = (x + .5) / n, (y + .5) / n
            up = (abs(u - .32) < .07 and .35 < v < .8) or (.18 < v < .42 and abs(u - .32) < (v - .18) * .75)
            dn = (abs(u - .68) < .07 and .2 < v < .65) or (.58 < v < .82 and abs(u - .68) < (.82 - v) * .75)
            img.SetRGB(x, y, *((255, 255, 255) if up or dn else (0, 84, 166)))
            img.SetAlpha(x, y, 255)
    b = io.BytesIO(); img.SaveFile(b, wx.BITMAP_TYPE_PNG); images.append((n, b.getvalue()))
out = struct.pack("<HHH", 0, 1, len(images)); off = 6 + 16 * len(images)
for n, d in images:
    out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(d), off); off += len(d)
open(sys.argv[1], "wb").write(out + b"".join(d for _, d in images))
