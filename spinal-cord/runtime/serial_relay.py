"""Own one USB port and carry its byte stream through a private Unix socket."""
import argparse
import os
from pathlib import Path
from select import select
import socket
import sys
import time


def serve(path, device):
    import serial

    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(1)
        try:
            while True:
                port = serial.Serial(port=None, baudrate=2_000_000, timeout=0.1,
                                     write_timeout=2, exclusive=True)
                port.port = device
                port.dtr = port.rts = False
                try:
                    port.open()
                    with port:
                        serve_port(listener, port)
                except (OSError, serial.SerialException):
                    port.close()
                    time.sleep(1)
        finally:
            path.unlink(missing_ok=True)


def serve_port(listener, port):
    peer = None
    try:
        while True:
            readers = [listener, port] + ([peer] if peer is not None else [])
            ready, _, _ = select(readers, [], [])
            if listener in ready:
                incoming, _ = listener.accept()
                if peer is None:
                    peer = incoming
                    peer.settimeout(2)
                else:
                    incoming.close()
            if port in ready:
                data = port.read(port.in_waiting or 1)
                if data and peer is not None:
                    try:
                        peer.sendall(data)
                    except OSError:
                        peer.close()
                        peer = None
            if peer is not None and peer in ready:
                try:
                    data = peer.recv(8192)
                except OSError:
                    data = b""
                if data:
                    port.write(data)
                else:
                    peer.close()
                    peer = None
    finally:
        if peer is not None:
            peer.close()


def connect(path):
    with socket.socket(socket.AF_UNIX) as wire:
        wire.connect(str(path))
        while True:
            ready, _, _ = select([sys.stdin, wire], [], [])
            if wire in ready:
                data = wire.recv(8192)
                if not data:
                    return
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
            if sys.stdin in ready:
                data = os.read(sys.stdin.fileno(), 8192)
                if not data:
                    return
                wire.sendall(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("--device", help="Open the serial port in relay mode")
    args = parser.parse_args()
    if args.device:
        serve(args.socket, args.device)
    else:
        connect(args.socket)


if __name__ == "__main__":
    main()
