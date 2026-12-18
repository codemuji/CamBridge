"""CamBridge command line entry point.

- ``pattern`` (Milestone 0): synthetic test pattern -> OBS Virtual Camera.
- ``serve``   (Milestone 1): HTTPS phone check page on a private address.
"""

from __future__ import annotations

import argparse
import sys
import threading

import qrcode

from .config import ServeConfig, default_host, private_ipv4_addresses
from .hub import StreamHub
from .output import OutputUnavailable, VirtualCamSink
from .producer import OutputStats, stream_pattern, stream_slot
from .server import make_server


def cmd_pattern(args: argparse.Namespace) -> int:
    sink = VirtualCamSink(fps=args.fps)
    try:
        sink.open()
    except OutputUnavailable as exc:
        print(exc.guidance(), file=sys.stderr)
        return 2
    except Exception as exc:  # unexpected backend failure
        print(f"Could not open the virtual camera: {exc}", file=sys.stderr)
        return 2

    rate = (f"{args.fps:g} FPS camera, {args.producer_fps:g} FPS producer"
            if args.producer_fps != args.fps
            else f"{args.fps:g} FPS")
    print(
        f"Streaming test pattern to OBS Virtual Camera "
        f"({rate}, 1280x720 BGR). Press Ctrl+C to stop."
    )
    try:
        sent = stream_pattern(sink, fps=args.producer_fps)
    except KeyboardInterrupt:
        sent = -1
    print(f"Stopped after {sent if sent >= 0 else 'interrupted'} frame(s).")
    return 0


def _resolve_serve_target(args: argparse.Namespace):
    """Validate host/TLS args. Returns (ServeConfig, base_url) or None."""
    host = args.host or default_host()
    if not host:
        print(
            "No private IPv4 address found. Check that the laptop is on the "
            "same Wi-Fi as the phone, or pick an adapter explicitly with "
            "--host. Detected addresses: "
            + (", ".join(private_ipv4_addresses()) or "none"),
            file=sys.stderr,
        )
        return None

    if args.insecure_http:
        print("WARNING: plain HTTP — the camera preview will NOT work "
              "(Safari requires HTTPS). Layout testing only.", file=sys.stderr)
    elif not (args.cert and args.key):
        print(
            "Missing certificate. Generate one with mkcert (see README), "
            "then pass --cert and --key. For layout-only testing use "
            "--insecure-http.",
            file=sys.stderr,
        )
        return None

    config = ServeConfig(host=host, port=args.port,
                         certfile=args.cert, keyfile=args.key)
    scheme = "https" if config.certfile else "http"
    return config, f"{scheme}://{host}:{args.port}"


def _start_hub(base: str) -> StreamHub:
    announced = {"done": False}

    def on_frame(_gen: int, _frame: object) -> None:
        if not announced["done"]:
            announced["done"] = True
            print("First video frame received from phone.")

    hub = StreamHub(on_state=lambda s: print(f"[state] {s}"),
                    on_frame=on_frame)
    hub.start()

    def print_pairing() -> None:
        ticket = hub.issue_ticket()
        url = hub.pair_url(base, ticket)
        print(f"\nPair URL (valid 60 s): {url}")
        try:
            qr = qrcode.QRCode(border=1)
            qr.add_data(url)
            qr.print_ascii(invert=True)
        except Exception:
            print("(QR rendering unavailable — use the URL above)")
        print("Scan with the iPhone camera, or press Enter here for a new code.\n")

    print_pairing()

    # Enter in this terminal issues a fresh QR (old unused code is invalidated).
    def stdin_watch() -> None:
        for _ in sys.stdin:
            print_pairing()

    if sys.stdin is not None and sys.stdin.isatty():
        threading.Thread(target=stdin_watch, daemon=True).start()
    return hub


def _make_server_or_exit(config: ServeConfig, hub: StreamHub):
    try:
        return make_server(config, hub=hub)
    except Exception as exc:
        hub.shutdown()
        print(f"Could not start server on {config.host}:{config.port}: {exc}",
              file=sys.stderr)
        return None


def cmd_serve(args: argparse.Namespace) -> int:
    resolved = _resolve_serve_target(args)
    if resolved is None:
        return 2
    config, base = resolved

    hub = _start_hub(base)
    server = _make_server_or_exit(config, hub)
    if server is None:
        return 2

    print(f"CamBridge serving {base}/ — Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        hub.request_stop()
        server.server_close()
        hub.shutdown()
    print("Server stopped.")
    return 0


def _prepare_run(args: argparse.Namespace):
    """Shared setup for ``run`` (terminal and UI modes).

    Returns (config, base, sink, hub, server, stop_event, out_stats,
    output_thread) or None after printing guidance. Order matters: camera
    opens before networking so OBS faults fail fast.
    """
    resolved = _resolve_serve_target(args)
    if resolved is None:
        return None
    config, base = resolved

    sink = VirtualCamSink(fps=args.fps)
    try:
        sink.open()
    except OutputUnavailable as exc:
        print(exc.guidance(), file=sys.stderr)
        return None
    except Exception as exc:
        print(f"Could not open the virtual camera: {exc}", file=sys.stderr)
        return None

    hub = _start_hub(base)
    server = _make_server_or_exit(config, hub)
    if server is None:
        sink.close()
        return None

    stop_event = threading.Event()
    out_stats = OutputStats()
    output_thread = threading.Thread(
        target=stream_slot,
        args=(sink, hub.slot),
        kwargs={"fps": args.fps, "stop_event": stop_event,
                "stats": out_stats},
        name="cambridge-output", daemon=True,
    )
    output_thread.start()
    return config, base, sink, hub, server, stop_event, out_stats, output_thread


def _shutdown_run(hub, server, stop_event, output_thread) -> None:
    stop_event.set()
    output_thread.join(timeout=5)
    hub.request_stop()
    server.server_close()
    hub.shutdown()


def _stats_monitor(hub, out_stats, stop_event) -> None:
    import time as _time
    prev_in = prev_out = prev_drops = 0
    prev_t = _time.monotonic()
    while not stop_event.wait(5.0):
        now = _time.monotonic()
        dt = now - prev_t
        din = hub.frames_received - prev_in
        dout = out_stats.sent - prev_out
        ddrops = hub.slot.dropped + hub.slot.rejected - prev_drops
        slate_pct = (100.0 * out_stats.slate / out_stats.sent
                     if out_stats.sent else 0.0)
        age_ms = (1000.0 * out_stats.age_sum / out_stats.sent
                  if out_stats.sent else 0.0)
        print(f"[stats] in={din / dt:5.1f}fps out={dout / dt:5.1f}fps "
              f"drops={ddrops} slate={slate_pct:4.1f}% "
              f"frame_age={age_ms:5.1f}ms", flush=True)
        prev_in, prev_out = hub.frames_received, out_stats.sent
        prev_drops = hub.slot.dropped + hub.slot.rejected
        prev_t = now


def cmd_run(args: argparse.Namespace) -> int:
    """Full path: HTTPS pairing + WebRTC in, OBS Virtual Camera out."""
    prepared = _prepare_run(args)
    if prepared is None:
        return 2
    config, base, sink, hub, server, stop_event, out_stats, output_thread = (
        prepared)

    threading.Thread(target=_stats_monitor,
                     args=(hub, out_stats, stop_event),
                     daemon=True, name="cambridge-stats").start()

    print(f"CamBridge running: phone -> {base}/ -> OBS Virtual Camera "
          f"({args.fps:g} FPS). Neutral slate until first frame. Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _shutdown_run(hub, server, stop_event, output_thread)
    print("Stopped.")
    return 0


def cmd_run_ui(args: argparse.Namespace) -> int:
    """``run --ui``: same pipeline, Tkinter controls on the main thread."""
    from .desktop import DesktopApp

    prepared = _prepare_run(args)
    if prepared is None:
        return 2
    config, base, sink, hub, server, stop_event, out_stats, output_thread = (
        prepared)

    serve_thread = threading.Thread(target=server.serve_forever,
                                    daemon=True, name="cambridge-http")
    serve_thread.start()
    print(f"CamBridge UI: {base}/ — desktop window controls pairing/stop.")

    try:
        DesktopApp(
            hub, base, on_quit=lambda: None, out_stats=out_stats,
            cert_note="HTTPS" if base.startswith("https") else "HTTP",
        ).run()
    finally:
        server.shutdown()
        _shutdown_run(hub, server, stop_event, output_thread)
    print("Stopped.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cambridge",
        description="Personal wireless webcam for Windows.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "pattern",
        help="Send a synthetic moving test pattern to the virtual camera.",
    )
    p.add_argument("--fps", type=float, default=30.0,
                   help="Virtual camera frame rate (default: 30)")
    p.add_argument("--producer-fps", type=float, default=None,
                   help="Pattern generation rate; defaults to --fps. "
                        "Set lower (e.g. 5) to demonstrate stale-frame "
                        "repetition in the output.")

    s = sub.add_parser(
        "serve",
        help="Serve the phone camera check page over HTTPS on a private IP.",
    )
    s.add_argument("--host", default=None,
                   help="Private IPv4 to bind (default: first detected)")
    s.add_argument("--port", type=int, default=8443)
    s.add_argument("--cert", default=None, help="TLS certificate file (PEM)")
    s.add_argument("--key", default=None, help="TLS private key file (PEM)")
    s.add_argument("--insecure-http", action="store_true",
                   help="DEV ONLY: plain HTTP for layout testing. "
                        "Camera preview will not work.")

    r = sub.add_parser(
        "run",
        help="Full pipeline: pair phone over HTTPS, stream WebRTC, "
             "publish OBS Virtual Camera.",
    )
    r.add_argument("--host", default=None,
                   help="Private IPv4 to bind (default: first detected)")
    r.add_argument("--port", type=int, default=8443)
    r.add_argument("--cert", default=None, help="TLS certificate file (PEM)")
    r.add_argument("--key", default=None, help="TLS private key file (PEM)")
    r.add_argument("--fps", type=float, default=30.0,
                   help="Virtual camera output rate (default: 30)")
    r.add_argument("--insecure-http", action="store_true",
                   help="DEV ONLY: plain HTTP. Camera preview will not work.")
    r.add_argument("--ui", action="store_true",
                   help="Show the Tkinter desktop window instead of the "
                        "terminal QR/stats interface.")

    d = sub.add_parser(
        "doctor",
        help="Report readiness (Python, deps, certs, OBS, port) — no side effects.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "pattern":
        if args.producer_fps is None:
            args.producer_fps = args.fps
        return cmd_pattern(args)
    if args.command == "serve":
        return cmd_serve(args)
    if args.command == "run":
        if getattr(args, "ui", False):
            return cmd_run_ui(args)
        return cmd_run(args)
    if args.command == "doctor":
        from .doctor import run_doctor
        return run_doctor()
    return 1  # unreachable while subparsers are required


if __name__ == "__main__":
    raise SystemExit(main())
