#!/usr/bin/env python3
"""Use an Android tablet (over USB) as an extra monitor on GNOME Wayland."""
import os
import shutil
import socket
import struct
import subprocess
import threading
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

PORT = 27183
BITRATE_KBPS = 20000  # USB 2.0 has plenty of headroom; raise if text looks soft
FPS = 60
# Monitor size relative to the tablet panel; the tablet upscales the video.
# 1.0 is sharpest, but at 2000x1200 the GPU readback and color conversion held
# GNOME well under 60 fps on the reference laptop.
SCALE = 0.8

HELLO = struct.Struct(">ii")
TOUCH = struct.Struct(">BBff")

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"


def parse_hello(data):
    width, height = HELLO.unpack(data)
    if not (320 <= width <= 4096 and 240 <= height <= 4096):
        raise ValueError(f"bad tablet size {width}x{height}")
    return int(width * SCALE) & ~1, int(height * SCALE) & ~1  # H.264 4:2:0 needs even dimensions


def parse_touch(data, width, height):
    """Return (action, slot, x_px, y_px)."""
    action, slot, x, y = TOUCH.unpack(data)
    if action > 2 or slot > 9 or not (x == x and y == y):  # x != x is NaN
        raise ValueError("bad touch event")
    return action, slot, min(max(x, 0.0), 1.0) * (width - 1), min(max(y, 0.0), 1.0) * (height - 1)


def encoder_candidates():
    """H.264 encoders, best first. Properties differ between GStreamer versions."""
    rate, gop = BITRATE_KBPS, FPS * 2
    return [
        # NVIDIA, GStreamer 1.22+ and then older releases
        f"nvh264enc preset=p3 tune=ultra-low-latency zerolatency=true rc-mode=cbr bitrate={rate} gop-size={gop}",
        f"nvh264enc preset=low-latency-hq zerolatency=true rc-mode=cbr bitrate={rate} gop-size={gop}",
        # Intel and AMD
        f"vah264enc rate-control=cbr bitrate={rate} key-int-max={gop} b-frames=0",
        f"vah264lpenc rate-control=cbr bitrate={rate} key-int-max={gop}",
        f"vaapih264enc rate-control=cbr bitrate={rate} keyframe-period={gop} max-bframes=0",
        # CPU
        f"x264enc tune=zerolatency speed-preset=ultrafast bitrate={rate} key-int-max={gop}",
        f"openh264enc complexity=low bitrate={rate * 1000} gop-size={gop}",
    ]


def encoder_works(encoder):
    """Encode a few frames: an element can be installed and still fail on this hardware."""
    try:
        pipeline = Gst.parse_launch(
            "videotestsrc num-buffers=5 ! video/x-raw,width=640,height=480 "
            f"! videoconvert ! {encoder} ! fakesink")
    except GLib.Error:
        return False  # element or property missing
    pipeline.set_state(Gst.State.PLAYING)
    message = pipeline.get_bus().timed_pop_filtered(
        5 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipeline.set_state(Gst.State.NULL)
    return message is not None and message.type == Gst.MessageType.EOS


def pick_encoder(candidates, works=encoder_works):
    for encoder in candidates:
        if works(encoder):
            return encoder
    raise RuntimeError("no working H.264 encoder: sudo apt install gstreamer1.0-plugins-ugly")


def new_connector(before, after):
    """Name of the monitor that appeared between two monitor listings."""
    return next(iter(sorted(after - before)), None)


class VirtualMonitor:
    """A Mutter virtual monitor streamed as H.264, plus touch input. Disappears on close()."""

    def __init__(self, width, height, encoder, on_frame, on_error, on_closed):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.on_frame = on_frame
        self.pipeline = self.redraw = None
        self.subscriptions = []
        before = self._connectors()
        self.rd = self.call(RD, "/org/gnome/Mutter/RemoteDesktop", RD, "CreateSession")[0]
        try:
            session_id = self.call(RD, self.rd, "org.freedesktop.DBus.Properties", "Get",
                                   GLib.Variant("(ss)", (RD + ".Session", "SessionId")))[0]
            cast = self.call(SC, "/org/gnome/Mutter/ScreenCast", SC, "CreateSession", GLib.Variant(
                "(a{sv})", ({"remote-desktop-session-id": GLib.Variant("s", session_id)},)))[0]
            self.stream = self.call(SC, cast, SC + ".Session", "RecordVirtual", GLib.Variant(
                "(a{sv})", ({"cursor-mode": GLib.Variant("u", 1)},)))[0]  # 1 = cursor in the image

            ready = threading.Event()

            def stream_added(*args):
                self.node_id = args[5].unpack()[0]
                ready.set()

            self.subscriptions = [
                self.bus.signal_subscribe(SC, SC + ".Stream", "PipeWireStreamAdded", self.stream,
                                          None, Gio.DBusSignalFlags.NONE, stream_added),
                self.bus.signal_subscribe(RD, RD + ".Session", "Closed", self.rd, None,
                                          Gio.DBusSignalFlags.NONE, lambda *_: on_closed()),
            ]
            self.call(RD, self.rd, RD + ".Session", "Start")
            if not ready.wait(5):
                raise RuntimeError("Mutter did not provide a PipeWire stream")
            self._play(width, height, encoder, on_error)
            for _ in range(50):
                connector = new_connector(before, self._connectors())
                if connector:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("the virtual monitor did not show up")
            self.redraw = PointerRedraw(self, connector)
        except BaseException:
            self.close()
            raise

    def _play(self, width, height, encoder, on_error):
        # Consuming this stream with these caps is what creates the monitor, at this size.
        # The leaky queue drops stale frames before encoding, so lag never piles up.
        # keepalive-time: Mutter only sends frames on change; resend so a static screen shows up.
        self.pipeline = Gst.parse_launch(
            f"pipewiresrc path={self.node_id} do-timestamp=true keepalive-time=100 "
            f"! video/x-raw,width={width},height={height},max-framerate={FPS}/1 "
            f"! queue leaky=downstream max-size-buffers=1 ! videoconvert ! video/x-raw,format=NV12 "
            f"! {encoder} ! h264parse config-interval=-1 "
            f"! video/x-h264,stream-format=byte-stream,alignment=au "
            f"! appsink name=sink emit-signals=true sync=false max-buffers=1")
        self.pipeline.get_by_name("sink").connect("new-sample", self._send)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", lambda _bus, m: on_error(m.parse_error()[0].message))
        self.pipeline.set_state(Gst.State.PLAYING)

    def restart_video(self):
        """After a layout change Mutter only sends empty buffers until we reconnect."""
        self.pipeline.set_state(Gst.State.NULL)
        self.pipeline.set_state(Gst.State.PLAYING)

    def _send(self, sink):
        buf = sink.emit("pull-sample").get_buffer()
        ok = self.on_frame(buf.extract_dup(0, buf.get_size()))
        return Gst.FlowReturn.OK if ok else Gst.FlowReturn.EOS

    def call(self, name, path, iface, method, args=None):
        result = self.bus.call_sync(name, path, iface, method, args, None,
                                    Gio.DBusCallFlags.NONE, 5000, None)
        return result.unpack()

    def _connectors(self):
        name = "org.gnome.Mutter.DisplayConfig"
        state = self.call(name, "/org/gnome/Mutter/DisplayConfig", name, "GetCurrentState")
        return {monitor[0][0] for monitor in state[1]}

    def touch(self, action, slot, x, y):
        if action == 2:
            method, args = "NotifyTouchUp", GLib.Variant("(u)", (slot,))
        else:
            method = "NotifyTouchDown" if action == 0 else "NotifyTouchMotion"
            args = GLib.Variant("(sudd)", (self.stream, slot, x, y))
        self.call(RD, self.rd, RD + ".Session", method, args)

    def close(self):
        if self.redraw:
            self.redraw.close()
        for sub in self.subscriptions:
            self.bus.signal_unsubscribe(sub)
        if self.pipeline:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
        try:
            self.call(RD, self.rd, RD + ".Session", "Stop")
        except GLib.Error:
            pass  # session already gone


class PointerRedraw:
    """Makes Mutter redraw the virtual monitor when only the pointer moves.

    On its own the virtual stream gets no frame then, so the pointer looks frozen
    on the tablet. A second recording of the same monitor fixes that. Its frames
    are thrown away, so it asks for just one per second.
    """

    def __init__(self, monitor, connector):
        self.monitor, self.connector = monitor, connector
        self.lock = threading.RLock()
        self.pipeline = self.session = None
        self.subscriptions = []
        self.closed = False
        self._record()

    def _record(self):
        bus, call = self.monitor.bus, self.monitor.call
        self.session = call(SC, "/org/gnome/Mutter/ScreenCast", SC, "CreateSession",
                            GLib.Variant("(a{sv})", ({},)))[0]
        stream = call(SC, self.session, SC + ".Session", "RecordMonitor", GLib.Variant(
            "(sa{sv})", (self.connector, {"cursor-mode": GLib.Variant("u", 1)})))[0]
        self.subscriptions = [
            bus.signal_subscribe(SC, SC + ".Stream", "PipeWireStreamAdded", stream, None,
                                 Gio.DBusSignalFlags.NONE, lambda *a: self._drain(a[5].unpack()[0])),
            # Mutter ends this recording whenever the monitor layout changes (Settings).
            # Give it a moment to settle before reconnecting.
            bus.signal_subscribe(SC, SC + ".Session", "Closed", self.session, None,
                                 Gio.DBusSignalFlags.NONE,
                                 lambda *_: GLib.timeout_add(1000, self._restart)),
        ]
        call(SC, self.session, SC + ".Session", "Start")

    def _drain(self, node_id):
        with self.lock:
            if not self.closed and not self.pipeline:
                self.pipeline = Gst.parse_launch(
                    f"pipewiresrc path={node_id} ! video/x-raw,max-framerate=1/1 ! fakesink sync=false")
                self.pipeline.set_state(Gst.State.PLAYING)

    def _stop(self):
        for sub in self.subscriptions:
            self.monitor.bus.signal_unsubscribe(sub)
        self.subscriptions = []
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None
        try:
            self.monitor.call(SC, self.session, SC + ".Session", "Stop")
        except GLib.Error:
            pass  # session already gone

    def _restart(self):
        with self.lock:
            if self.closed:
                return
            self._stop()
            self.monitor.restart_video()
            try:
                self._record()
            except GLib.Error as error:
                print("pointer redraw lost:", error.message)

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()


def recv_exact(conn, size):
    data = b""
    while len(data) < size:
        chunk = conn.recv(size - len(data))
        if not chunk:
            raise ConnectionError("tablet disconnected")
        data += chunk
    return data


def hang_up(conn):
    try:
        conn.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def serve(conn, encoder):
    conn.settimeout(10)
    width, height = parse_hello(recv_exact(conn, HELLO.size))
    conn.settimeout(None)

    def send_frame(data):
        try:
            conn.sendall(struct.pack(">i", len(data)) + data)
            return True
        except OSError:
            hang_up(conn)
            return False

    def video_error(message):
        print("video error:", message)
        hang_up(conn)

    monitor = VirtualMonitor(width, height, encoder, send_frame, video_error,
                             on_closed=lambda: hang_up(conn))
    try:
        print(f"tablet connected: {width}x{height}")
        while True:
            monitor.touch(*parse_touch(recv_exact(conn, TOUCH.size), width, height))
    finally:
        hang_up(conn)  # unblocks a pending sendall so the pipeline can stop
        monitor.close()


def keep_usb_forwarding():
    """adb reverse is lost on every replug, so keep re-applying it."""
    while True:
        subprocess.run(["adb", "reverse", f"tcp:{PORT}", f"tcp:{PORT}"], capture_output=True)
        time.sleep(3)


def main():
    if not shutil.which("adb"):
        raise SystemExit("adb not found: sudo apt install adb")
    Gst.init(None)
    missing = [e for e in ("pipewiresrc", "videoconvert", "h264parse", "appsink")
               if not Gst.ElementFactory.find(e)]
    if missing:
        raise SystemExit(f"missing GStreamer elements {missing}: use ./run.sh or ./install.sh")
    if os.environ.get("XDG_SESSION_TYPE") == "x11":
        raise SystemExit("X11 session: log out and pick the Wayland (default Ubuntu) session")
    encoder = pick_encoder(encoder_candidates())
    print("encoder:", encoder.split()[0])
    threading.Thread(target=GLib.MainLoop().run, daemon=True).start()
    threading.Thread(target=keep_usb_forwarding, daemon=True).start()
    # Loopback only: the tablet reaches this through the USB cable, the network cannot.
    server = socket.create_server(("127.0.0.1", PORT))
    print(f"waiting for the tablet on port {PORT} (Ctrl+C to quit)")
    try:
        while True:
            conn, _ = server.accept()
            with conn:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                try:
                    serve(conn, encoder)
                except (OSError, ValueError, RuntimeError, GLib.Error) as error:
                    print("disconnected:", error)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
