"""StemSplitterZ: local six-stem separation for macOS."""
__version__ = "1.1.0"
STEMS = ("drums", "bass", "vocals", "guitar", "piano", "other")  # what the splitting models make
ALL_STEMS = (*STEMS, "kick")  # and the kick, split off the drums afterwards; the engine's order
