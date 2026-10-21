import time
from unittest.mock import Mock

from .mumble import Mumble
from . import mumble_pb2
from . import MumbleUDP_pb2
from .crypto import CryptStateOCB2
from .constants import PYMUMBLE_MSG_TYPES_CRYPTSETUP


def make_client():
    client = Mumble('localhost', 'udp-test')
    client.init_connection()
    client.control_socket = Mock()
    client.control_socket.send.side_effect = lambda packet: len(packet)
    client.media_socket = Mock()
    client.media_socket.send.side_effect = lambda packet: len(packet)
    message = mumble_pb2.CryptSetup()
    message.key = bytes(range(16))
    message.client_nonce = bytes([0x55] * 16)
    message.server_nonce = bytes([0x66] * 16)
    server = CryptStateOCB2()
    server.set_key(message.key, message.server_nonce, message.client_nonce)
    client.crypt_setup(message)
    return client, server


def echo_ping(client, server):
    encrypted = client.media_socket.send.call_args[0][0]
    ping = server.decrypt(encrypted, len(encrypted) - 4)
    assert ping[0] == 1
    MumbleUDP_pb2.Ping.FromString(ping[1:])
    client.media_socket.recv.return_value = server.encrypt(ping)
    client.read_media_messages()


def test_probe_then_encrypted_audio():
    client, server = make_client()
    assert not client.udp_active
    packet = bytes((0,)) + MumbleUDP_pb2.Audio(target=0, frame_number=1, opus_data=b'x').SerializeToString()
    client.send_audio_packet(packet)
    assert client.control_socket.send.call_args[0][0][6:] == packet
    echo_ping(client, server)
    assert client.udp_active
    assert client.udp_ping_stats['nb'] == 1
    client.control_socket.send.reset_mock()
    packet = bytes((0,)) + MumbleUDP_pb2.Audio(target=0, frame_number=3, opus_data=b'abc').SerializeToString()
    client.send_audio_packet(packet)
    encrypted = client.media_socket.send.call_args[0][0]
    assert server.decrypt(encrypted, len(encrypted) - 4) == packet
    client.control_socket.send.assert_not_called()


def test_timeout_fallback_and_recovery():
    client, server = make_client()
    echo_ping(client, server)
    client.udp_last_received = time.monotonic() - 21
    client.send_audio_packet(b'\x00\x01')
    assert not client.udp_active
    assert client.control_socket.send.called
    client.send_udp_ping()
    echo_ping(client, server)
    assert client.udp_active


def test_send_failure_falls_back():
    client, server = make_client()
    echo_ping(client, server)
    client.media_socket.send.side_effect = OSError('unreachable')
    client.send_audio_packet(b'\x00\x01')
    assert not client.udp_active
    assert client.control_socket.send.called


def test_udp_audio_uses_existing_receiver():
    client, server = make_client()
    client.sound_output = Mock()
    client.sound_received = Mock()
    packet = bytes((0,)) + MumbleUDP_pb2.Audio(sender_session=1, frame_number=1, opus_data=b'x').SerializeToString()
    client.media_socket.recv.return_value = server.encrypt(packet)
    client.read_media_messages()
    client.sound_received.assert_called_once_with(packet)
    assert not client.udp_active


def test_bad_tag_and_replay_are_dropped():
    client, server = make_client()
    echo_ping(client, server)
    good_count = client.crypt_state.uiGood
    client.read_media_messages()
    assert client.crypt_state.uiGood == good_count
    encrypted = bytearray(server.encrypt(b'\x80\x01\x00\x00'))
    encrypted[1] ^= 1
    client.media_socket.recv.return_value = bytes(encrypted)
    client.read_media_messages()
    assert client.crypt_state.uiGood == good_count


def test_malformed_ping_is_dropped():
    client, server = make_client()
    client.media_socket.recv.return_value = server.encrypt(b'\x01\x80')
    client.read_media_messages()
    assert not client.udp_active


def test_nonce_resync_and_request():
    client, server = make_client()
    client.send_message = Mock()
    expected_nonce = bytes(client.crypt_state.encrypt_iv)
    client.crypt_setup(mumble_pb2.CryptSetup())
    message_type, response = client.send_message.call_args[0]
    assert message_type == PYMUMBLE_MSG_TYPES_CRYPTSETUP
    assert response.client_nonce == expected_nonce
    message = mumble_pb2.CryptSetup()
    message.server_nonce = bytes([0x77] * 16)
    client.crypt_setup(message)
    assert client.crypt_state.decrypt_iv == message.server_nonce
    assert not client.udp_active


def test_decrypt_failure_requests_resync_with_rate_limit():
    client, server = make_client()
    client.send_message = Mock()
    client.udp_last_resync = time.monotonic() - 6
    client.media_socket.recv.return_value = b'\x00' * 12
    client.read_media_messages()
    client.read_media_messages()
    client.send_message.assert_called_once()
    assert client.send_message.call_args[0][0] == PYMUMBLE_MSG_TYPES_CRYPTSETUP


def test_disabled_udp_and_cleanup():
    client = Mumble('localhost', 'tcp-test', udp=False)
    client.init_connection()
    assert not client.udp_enabled
    assert client.media_socket is None
    client.control_socket = Mock()
    client.media_socket = Mock()
    control, media = client.control_socket, client.media_socket
    client.close_connection()
    control.close.assert_called_once()
    media.close.assert_called_once()
    assert client.control_socket is None
    assert client.media_socket is None