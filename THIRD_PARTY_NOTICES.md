# Third-party components

The portable Windows archive retains the upstream license files inside `runtime/`. Do not remove those notices when redistributing it. The repository's source ZIP omits the runtime.

| Bundled component | Snapshot version | Declared license |
| --- | --- | --- |
| CPython | 3.12.10 | PSF license and incorporated-software notices; see `runtime/LICENSE.txt` |
| NumPy | 2.5.5 | BSD-3-Clause, 0BSD, MIT, Zlib, CC0-1.0; see its bundled notices |
| OpenCV Python | 5.1.0.95 | Apache-2.0 plus third-party notices |
| Pillow | 13.0.0 | MIT-CMU plus bundled notices |
| pydantic-monty | 1.7.0 | MIT |
| pydantic-monty-client | 1.7.0 | MIT |
| pydantic-monty-runtime | 1.7.0 | MIT, Python-2.0.1, Apache-2.0 |
| typing-extensions | 4.16.0 | PSF-2.0 |
| vgamepad | 0.2.0 | MIT |
| windows-capture | 2.0.1 | MIT |

See each package's `.dist-info` metadata and license files under `runtime/Lib/site-packages/` for the controlling terms. OpenCV's `LICENSE-3RD-PARTY.txt` and Python's runtime notices include additional incorporated libraries. This table is an index, not a replacement for those terms.

Chiaki-ng, ViGEmBus, Tesseract, and Codex are installed separately from their own distribution channels; their executables, account configuration, and credentials are not included in this project's portable archive. They retain their own licenses and service terms.

This project is not an official Rockstar, PlayStation, OpenAI, or Chiaki product. No game installation or game footage is included in the release package.
