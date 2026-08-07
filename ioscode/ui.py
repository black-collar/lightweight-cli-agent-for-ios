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
"""

from __future__ import annotations

import os
import sys
from typing import Callable, List, Optional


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

    def render() -> None:
        line = "".join(buf)
        console.print(f"\r{prompt}{line}\x1b[K", end="", highlight=False)
        back = len(line) - cur
        if back > 0:
            console.print(f"\x1b[{back}D", end="", highlight=False)

    def submit() -> str:
        return "".join(buf)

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
            if c == 0x04 and not buf:        # Ctrl+D on empty line
                raise EOFError
            if c == 0x0F:                    # Ctrl+O -> verbose toggle
                console.print()
                if on_ctrl_o is not None:
                    on_ctrl_o()
                render()
                continue
            if c == 0x0C:                    # Ctrl+L -> clear screen
                console.print("\x1b[2J\x1b[H", end="", highlight=False)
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

        return submit()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        console.print()
