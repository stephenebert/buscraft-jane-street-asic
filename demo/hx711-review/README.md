# Recreate the one-minute HX711 comparison

Extract `Buscraft-quick-review.zip` into a new directory. Run these commands from this folder, replacing the archive path with that directory.

```sh
python3 evidence.py /path/to/extracted-quick-review replay.json
python3 render.py replay.json hx711-review-replay.gif
```

Only the renderer needs Pillow 10.4 or later. The supplied GIF uses the optional `--font` and `--bold-font` flags with Arial and Arial Bold. Letter shapes can vary with installed fonts.

The panels compare two full-conversion QEMU Linux boots using functional 50 MHz routed gates. Conversion numbers align the recordings. Display dwell times are editorial. The pin axes show the recorded microseconds around clock rise 24. Linux discards conversions 3 and 6 when changing channels. The short, one-shot experiment is checked separately and contributes no pixels to the comparison.
