"""
ui.py
=====
A tiny raw-mode line editor used at the REPL prompt. No external
dependencies and no GNU readline required, so it works identically on
desktop and on 32-bit iSH.

Supported keys:
  Enter / Ctrl+M        submit
  Backspace / Ctrl+H    delete left
  Delete                delete right
  Left / Right          move cursor
  Up / Down             history
  Home (Ctrl+A) / End   jump to line start/end
  Ctrl+U                clear line
  Ctrl+L                clear screen
  Ctrl+O                expand / collapse verbose tool output
  Ctrl+C                interrupt
  Ctrl+D                exit (on an empty line)

When stdin is not a tty it falls back to plain input().

Note: cursor-positioning sequences are written straight to stdout and
never through rich's Console, because rich strips leading ``\\r`` and
re-interprets ``[...]`` as markup — which breaks the redraw and mangles
typed text like "[red]".
"""

from __future__ import annotations

import os
import sys
from io import StringIO
from typing import Callable, List, Optional


def _styled_prompt(prompt: str, console) -> str:
    """Render the rich-markup prompt to a plain ANSI string, once."""
    if not console.color_system:
        import re as _re
        return _re.sub(r"\[/?[a-zA-Z0-9 #_+.-]*\]", "", prompt)
    buf = StringIO()
    from rich.console import Console

    sub = Console(
        file=buf,
        force_terminal=True,
        color_system=console.color_system,
        highlight=False,
        width=console.width,
        legacy_windows=getattr(console, "legacy_windows", False),
    )
    sub.print(prompt, end="", highlight=False)
    return buf.getvalue()


def read_line(
    prompt: str,
    console,
    history: Optional[List[str]] = None,
    on_ctrl_o: Optional[Callable[[], None]] = None,
) -> str:
    """Read one line of input, honouring the keybindings above."""
    if not sys.stdin.isatty():
        console.print(prompt, end="", highlight=False)
        return input("")

    fd = sys.stdin.fileno()

    import tty
    import termios

    old = termios.tcgetattr(fd)
    buf: List[str] = []
    cur = 0
    hist = list(history or [])
    hidx = len(hist)
    sprompt = _styled_prompt(prompt, console)

    def render() -> None:
        line = "".join(buf)
        sys.stdout.write(f"\r{sprompt}{line}\x1b[K")
        back = len(line) - cur
        if back > 0:
            sys.stdout.write(f"\x1b[{back}D")
        sys.stdout.flush()

    def read_byte() -> Optional[bytes]:
        b = os.read(fd, 1)
        return b if b else None

    try:
        tty.setraw(fd)
        render()
        while True:
            b = read_byte()
            if b is None:
                break
            c = b[0]

            if c in (0x0D, 0x0A):            # Enter
                break
            if c == 0x03:                    # Ctrl+C
                raise KeyboardInterrupt
            if c == 0x04:                    # Ctrl+D -> exit (empty line), else ignore
                if not buf:
                    raise EOFError
                continue
            if c == 0x0F:                    # Ctrl+O -> verbose toggle
                sys.stdout.write("\n")
                if on_ctrl_o is not None:
                    on_ctrl_o()
                render()
                continue
            if c == 0x0C:                    # Ctrl+L -> clear screen
                sys.stdout.write("\x1b[2J\x1b[H")
                sys.stdout.flush()
                render()
                continue
            if c == 0x15:                    # Ctrl+U -> clear line
                buf.clear(); cur = 0; render(); continue
            if c == 0x01:                    # Ctrl+A -> Home
                cur = 0; render(); continue
            if c == 0x05:                    # Ctrl+E -> End
                cur = len(buf); render(); continue
            if c in (0x7F, 0x08):            # Backspace
                if cur > 0:
                    del buf[cur - 1]
                    cur -= 1
                    render()
                continue
            if c == 0x1B:                    # escape sequences
                seq = read_byte()
                if seq == b"O":              # SS3 (Home/End on some terminals)
                    read_byte()
                    continue
                if seq == b"[":
                    digits = b""
                    while True:
                        nxt = read_byte()
                        if nxt is None:
                            break
                        if nxt[0] in range(48, 58):   # 0-9
                            digits += nxt
                            continue
                        if nxt == b"~":       # keypad / paste markers
                            if digits == b"3":  # Delete
                                if cur < len(buf):
                                    del buf[cur]
                                    render()
                            continue
                        if nxt == b"A" and hidx > 0:      # Up
                            hidx -= 1
                            buf[:] = list(hist[hidx]); cur = len(buf); render()
                        elif nxt == b"B":                 # Down
                            if hidx < len(hist):
                                hidx += 1
                                buf[:] = list(hist[hidx]) if hidx < len(hist) else []
                                cur = len(buf); render()
                        elif nxt == b"C" and cur < len(buf):   # Right
                            cur += 1; render()
                        elif nxt == b"D" and cur > 0:          # Left
                            cur -= 1; render()
                        elif nxt in (b"H", b"F"):              # Home / End
                            cur = 0 if nxt == b"H" else len(buf)
                            render()
                        break
                continue

            if c < 0x20:                   # any other control char: ignore
                continue

            # printable character (ASCII or UTF-8)
            if c >= 0x80:
                rest = b""
                if c & 0xE0 == 0xC0:
                    need = 1
                elif c & 0xF0 == 0xE0:
                    need = 2
                elif c & 0xF8 == 0xF0:
                    need = 3
                else:
                    need = 0
                for _ in range(need):
                    part = read_byte()
                    if part is None:
                        break
                    rest += part
                ch = (bytes([c]) + rest).decode("utf-8", errors="replace")
            else:
                ch = chr(c)
            buf.insert(cur, ch)
            cur += 1
            render()

        return "".join(buf)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\n")
        sys.stdout.flush()
