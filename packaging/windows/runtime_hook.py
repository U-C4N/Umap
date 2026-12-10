"""Use a non-GUI rendering backend before Matplotlib's first import."""
import os

os.environ.setdefault("MPLBACKEND", "Agg")
