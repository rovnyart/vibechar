#!/usr/bin/env python3
"""Explicit file opens refresh clean recovery without discarding unsaved edits."""

from pathlib import Path
import runpy
import tempfile

ROOT = Path(__file__).resolve().parent.parent
Session = runpy.run_path(str(ROOT / "scripts/test-terminal.py"))["Session"]
END = b"\x1b[1;5F"


def main():
    with tempfile.TemporaryDirectory(prefix="vibechar-reopen-pty-") as temporary:
        root = Path(temporary)
        for ending in ("\n", "\r\n"):
            state = root / ("lf" if ending == "\n" else "crlf")
            path = state.with_suffix(".txt")
            original = ending.join(f"line {n:03}" for n in range(1, 528))
            updated = ending.join(f"line {n:03}" for n in range(1, 533))
            path.write_bytes(original.encode())
            env = {"VIBECHAR_LINE_NUMBERS": "1"}

            with Session(path, state=state, extra_env=env) as editor:
                editor.send(END)
                editor.wait_until(lambda: (data := editor.checkpoint()) is not None
                                  and data["buffers"][0]["selection"]["start"] == len(original))
                editor.send(b"\x0ekeep another tab\x11")
                editor.finish()

            path.write_bytes(updated.encode())  # Another process appends five lines.
            for wrapped in (False, True):
                with Session(path, state=state, extra_env=env) as editor:
                    editor.wait_until(lambda: editor.checkpoint()["buffers"][0]["text"] == updated)
                    data = editor.checkpoint()
                    assert data["active"] == 0 and len(data["buffers"]) == 2
                    assert data["buffers"][1]["text"] == "keep another tab"
                    assert not data["buffers"][0]["dirty"]
                    if wrapped:
                        editor.send(b"\x1b[21~")  # F10
                    # The old EOF caret stays on line 527; Down reaches the new EOF.
                    editor.send(b"\x1b[B" * 6)
                    editor.wait_until(lambda: editor.checkpoint()["buffers"][0]["selection"]["start"] == len(updated))
                    editor.wait_until(lambda: "532 line 532" in editor.screen_text())
                    editor.send(b"\x1b[<64;10;10M")  # Wheel up, then back down.
                    editor.wait_until(lambda: "532 line 532" not in editor.screen_text())
                    editor.send(b"\x1b[<65;10;10M")
                    editor.wait_until(lambda: "532 line 532" in editor.screen_text())
                    editor.send(b"\x11")
                    editor.finish()
                    assert path.read_bytes() == updated.encode()

            # A shortened file clamps a reversed selection, retaining its direction.
            with Session(path, state=state, extra_env=env) as editor:
                editor.send(b"\x1b[1;6H\x11")  # Ctrl+Shift+Home, quit.
                editor.finish()
            shorter = "界\tnew\nlast"
            path.write_text(shorter)
            with Session(path, state=state, extra_env=env) as editor:
                editor.wait_until(lambda: editor.checkpoint()["buffers"][0]["text"] == shorter)
                buffer = editor.checkpoint()["buffers"][0]
                assert buffer["selection"] == {"start": 0, "end": len(shorter)}
                assert buffer["selection_head"] == 0
                editor.send(END + b"!\x11")  # Leave an unsaved edit.
                editor.finish()

            path.write_text("new disk version\nnever overwrite this")
            with Session(path, state=state, extra_env=env) as editor:
                editor.wait_for(b"Recovered unsaved changes")
                buffer = editor.checkpoint()["buffers"][0]
                assert buffer["text"] == shorter + "!" and buffer["dirty"]
                assert len(editor.checkpoint()["buffers"]) == 2
                editor.send(b"\x11")
                editor.finish()
            assert path.read_text() == "new disk version\nnever overwrite this"

        # A failed read must leave the last known contents and selection recoverable.
        path, state = root / "unreadable.txt", root / "unreadable-state"
        path.write_text("last known contents")
        with Session(path, state=state) as editor:
            editor.send(b"\x11")
            editor.finish()
        checkpoint = state / "session.json"
        before = checkpoint.read_bytes()
        path.write_bytes(b"\xff")
        with Session(path, state=state, expect_ready=False) as editor:
            editor.failed_start(b"UTF-8")
        assert checkpoint.read_bytes() == before
        path.unlink()
        with Session(path, state=state, expect_ready=False) as editor:
            editor.failed_start(b"No such file")
        assert checkpoint.read_bytes() == before

    print("PASS: clean 527→532 reopening, arrows/wheel with both wrap modes, CRLF, "
          "selection clamping, other tabs, dirty recovery and failed reads")


if __name__ == "__main__":
    main()
