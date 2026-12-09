"""Headless recording core: devices, recorder, WAV files, takes and live monitoring.

Nothing here imports tkinter, Windows APIs or the audio driver; the audio object is
passed in (sounddevice in the app, fakes in tests).
"""
