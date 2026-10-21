#!/usr/bin/env python3
"""Minimal Mumble 1.5+ UDP connectivity test.

Fill in the connection settings below and run this file from any directory:

    python examples/test_udp.py
"""

import logging
import os
import sys
import time

# Allow this example to be run directly from the repository checkout.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pymumble_py3
from pymumble_py3 import messages
from pymumble_py3.constants import (
    PYMUMBLE_CLBK_CONNECTED,
    PYMUMBLE_CLBK_DISCONNECTED,
    PYMUMBLE_CLBK_PERMISSIONDENIED,
)
from pymumble_py3.errors import ConnectionRejectedError, UnknownChannelError


# Fill in these values before running the example.
SERVER = "audio.ceruleanavi.net"
PORT = 64738
USERNAME = "1005"
PASSWORD = "yoyo14185721"
CHANNEL = "UDP Test"

# The channel is created below the Mumble root when it does not exist.
CREATE_MISSING_CHANNEL = True
CHANNEL_TIMEOUT = 10.0
HOLD_SECONDS = 5.0


log = logging.getLogger("pymumble-udp-test")


def configure_logging():
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def find_channel(mumble, name):
    try:
        return mumble.channels.find_by_name(name)
    except UnknownChannelError:
        return None


def wait_for_channel(mumble, name, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        channel = find_channel(mumble, name)
        if channel is not None:
            return channel
        time.sleep(0.1)
    return None


def wait_until_in_channel(mumble, channel_id, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        myself = mumble.users.myself
        if myself is not None and myself.get("channel_id") == channel_id:
            return True
        time.sleep(0.1)
    return False


def on_connected():
    log.info("control connection established")


def on_disconnected():
    log.warning("control connection disconnected")


def on_permission_denied(event):
    kind = getattr(event, "type", "unknown")
    log.error("server denied an operation: %s; reason=%s",
              kind, getattr(event, "reason", ""))


def main():
    configure_logging()
    log.info("starting Mumble 1.5+ UDP test: server=%s:%s user=%s channel=%s",
             SERVER, PORT, USERNAME, CHANNEL)

    mumble = pymumble_py3.Mumble(
        SERVER,
        USERNAME,
        password=PASSWORD,
        port=PORT,
        reconnect=False,
        udp=True,
        debug=True,
    )
    mumble.set_receive_sound(False)
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_CONNECTED, on_connected)
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_DISCONNECTED, on_disconnected)
    mumble.callbacks.set_callback(PYMUMBLE_CLBK_PERMISSIONDENIED, on_permission_denied)

    try:
        log.info("starting Mumble control loop and encrypted UDP probing")
        mumble.start()
        mumble.is_ready()
        log.info("authentication completed: session=%s",
                 mumble.users.myself_session)

        channel = find_channel(mumble, CHANNEL)
        if channel is None:
            if not CREATE_MISSING_CHANNEL:
                raise RuntimeError("channel does not exist: %s" % CHANNEL)
            log.info("channel %r does not exist; requesting temporary channel creation",
                     CHANNEL)
            mumble.execute_command(
                messages.CreateChannel(0, CHANNEL, True),
                blocking=False,
            )
            channel = wait_for_channel(mumble, CHANNEL, CHANNEL_TIMEOUT)
            if channel is None:
                raise RuntimeError("timed out waiting for channel creation: %s" % CHANNEL)
            log.info("channel created: id=%s name=%s",
                     channel["channel_id"], channel["name"])
        else:
            log.info("found channel: id=%s name=%s",
                     channel["channel_id"], channel["name"])

        channel_id = channel["channel_id"]
        log.info("requesting move to channel id=%s", channel_id)
        mumble.execute_command(
            messages.MoveCmd(mumble.users.myself_session, channel_id),
            blocking=False,
        )
        if not wait_until_in_channel(mumble, channel_id, CHANNEL_TIMEOUT):
            raise RuntimeError("timed out waiting to enter channel: %s" % CHANNEL)
        log.info("entered channel %r", CHANNEL)

        deadline = time.monotonic() + HOLD_SECONDS
        last_udp_state = None
        while time.monotonic() < deadline:
            udp_state = getattr(mumble, "udp_active", False)
            if udp_state != last_udp_state:
                log.info("UDP audio transport active=%s; ping_stats=%s",
                         udp_state, getattr(mumble, "udp_ping_stats", {}))
                last_udp_state = udp_state
            time.sleep(0.1)

        log.info("held channel for %.1f seconds; final UDP state active=%s stats=%s",
                 HOLD_SECONDS, getattr(mumble, "udp_active", False),
                 getattr(mumble, "udp_ping_stats", {}))
        return 0
    except ConnectionRejectedError as exc:
        log.error("Mumble server rejected the connection: %s", exc)
        return 1
    except Exception:
        log.exception("UDP test failed")
        return 1
    finally:
        log.info("stopping Mumble client")
        try:
            mumble.stop()
        except Exception:
            log.exception("failed to stop Mumble client cleanly")


if __name__ == "__main__":
    raise SystemExit(main())
