"""source_extracts: downloads DLD open-data records into local extract files.

This is the only part of the project that talks to the internet. Everything
else (raw / integrated / reporting) reads the files this package writes.
Module map — one concept per file:

    config.py          load a YAML config file
    api_client.py      the HTTP client for the DLD gateway (politeness lives here)
    slots.py           date arithmetic: which days still need downloading
    extract_writer.py  writes downloaded records as immutable files
    watermarks.py      the "bookmark": remembers the last fully downloaded day
    download.py        the CLI that ties the above together (run nightly)
"""
