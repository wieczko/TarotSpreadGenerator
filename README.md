# Tarot Spread Generator

A Python/Tkinter application for generating tarot spreads of 1–10 cards, with Polish card meanings and optional text-to-speech.

## Requirements

- Python 3.10 or newer
- Tkinter

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tarot_spread_generator_gui.py
```

On Windows, activate the environment with `.venv\Scripts\Activate.ps1` and run the same Python commands.

The included `cards/` directory contains the Rider–Waite–Smith card illustrations (Pamela Colman Smith, first published in 1909). The app can also load images from a folder selected in the GUI. Saved spreads are stored locally in `saved_spreads.json`.

## Check

```bash
python -m unittest discover -s tests
```
