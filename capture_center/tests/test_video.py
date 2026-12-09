import subprocess
import sys
from pathlib import Path

from capture_center.video import Capture, list_devices


def test_enumeration_keeps_distinct_video_ids(monkeypatch):
    output = b'''
[in#0] "Capture" (video)
[in#0]   Alternative name "video-first"
[in#0] "Audio" (audio)
[in#0]   Alternative name "audio"
[in#0] "Capture" (video)
[in#0]   Alternative name "video-second"
'''
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        args, 1, stderr=output,
    ))
    assert list_devices(Path("ffmpeg")) == [("Capture", "video-first"), ("Capture", "video-second")]


def test_capture_reassembles_partial_reads_and_discards_truncated_frame():
    capture = Capture(Path("ffmpeg"), "probe", 2, 2, 60)
    capture._command = [
        sys.executable, "-c",
        "import sys,time; s=sys.stdout.buffer; s.write(b'abc'); s.flush(); "
        "time.sleep(.1); s.write(b'def123'); s.flush(); time.sleep(.5)",
    ]
    with capture:
        frame = capture.get_frame(timeout=3)
        assert frame is not None
        assert frame.nv12 == b"abcdef"
        assert capture.get_frame(after=frame.sequence, timeout=.8) is None
        assert capture.get_frame() is None
    assert not capture._reader.is_alive()
