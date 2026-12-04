import unittest
import math
from array import array
from unittest.mock import Mock, patch

import opuslib

from . import MumbleUDP_pb2
from .constants import PYMUMBLE_AUDIO_TYPE_OPUS
from .mumble import Mumble
from .soundqueue import SoundQueue
from .jitterbuffer import JitterBuffer, Packet
from .soundoutput import SoundOutput


class ReceiveMetadataTest(unittest.TestCase):
    def test_protobuf_passes_terminator_to_queue(self):
        client = Mumble('localhost', 'receive-test')
        client.init_connection()
        user = Mock()
        client.users[7] = user
        for payload in (b'encoded', b''):
            with self.subTest(payload=payload):
                user.sound.add.reset_mock()
                audio = MumbleUDP_pb2.Audio(sender_session=7, frame_number=4,
                                           opus_data=payload, is_terminator=True)
                client.sound_received_protobuf(audio.SerializeToString())
                user.sound.add.assert_called_once_with(
                    payload, 4, PYMUMBLE_AUDIO_TYPE_OPUS, audio.context,
                    is_terminator=True)

    def test_immediate_decode_preserves_metadata(self):
        client = Mock()
        with patch('pymumble_py3.soundqueue.opuslib.Decoder') as decoder:
            decoder.return_value.decode.return_value = b'\x01\x00' * 960
            queue = SoundQueue(client)
            chunk = queue.add(b'encoded', 0, PYMUMBLE_AUDIO_TYPE_OPUS, 0, True)
        self.assertTrue(chunk.is_terminator)
        self.assertFalse(chunk.concealed)
        self.assertEqual(len(chunk.pcm), 1920)


class TransmitTerminatorTest(unittest.TestCase):
    def test_streaming_frames_end_only_after_idle_and_keep_last_target(self):
        client = Mock(positional=None)
        output = SoundOutput(client, 0.02, 72000)
        output.encoder = Mock()
        output.encoder.encode.return_value = b'encoded'
        output.encoder_framesize = 0.02
        output.target = 3
        for now in (10, 10.02, 10.04):
            output.add_sound(b'\x01\x00' * 960)
            with patch('pymumble_py3.soundoutput.time', return_value=now):
                output.send_audio()
        packets = [MumbleUDP_pb2.Audio.FromString(call.args[0][1:])
                   for call in client.send_audio_packet.call_args_list]
        self.assertEqual(len(packets), 3)
        self.assertTrue(all(not packet.is_terminator for packet in packets))
        output.target = 0
        with patch('pymumble_py3.soundoutput.time', return_value=10.09):
            output.send_audio()
            output.send_audio()
        self.assertEqual(client.send_audio_packet.call_count, 4)
        ending = MumbleUDP_pb2.Audio.FromString(client.send_audio_packet.call_args.args[0][1:])
        self.assertTrue(ending.is_terminator)
        self.assertEqual(ending.target, 3)
        self.assertEqual(ending.frame_number, packets[-1].frame_number + 2)
        self.assertFalse(ending.opus_data)

    def test_clear_buffer_cancels_pending_terminator(self):
        client = Mock(positional=None)
        output = SoundOutput(client, 0.02, 72000)
        output.encoder = Mock()
        output._pending_terminator = (2, 1)
        output.clear_buffer()
        output.send_audio()
        client.send_audio_packet.assert_not_called()


class JitterBufferTest(unittest.TestCase):
    def packet(self, sequence, arrival=0.0, samples=960, terminator=False):
        return Packet(b'encoded', sequence, samples, 0, terminator, arrival)

    def test_waits_and_reorders_before_decoding(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(2))
        buffer.put(self.packet(0, 0.01))
        self.assertIsNone(buffer.pop(0.039))
        self.assertEqual(buffer.pop(0.04)[0].sequence, 0)
        self.assertEqual(buffer.pop(0.06)[0].sequence, 2)

    def test_missing_packet_is_concealed_only_at_deadline(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(0))
        buffer.put(self.packet(4, 0.04, terminator=True))
        self.assertFalse(buffer.pop(0.04)[2])
        self.assertIsNone(buffer.pop(0.059))
        self.assertTrue(buffer.pop(0.06)[2])
        self.assertTrue(buffer.pop(0.07)[2])
        packet, ending, concealed = buffer.pop(0.08)
        self.assertEqual(packet.sequence, 4)
        self.assertTrue(ending)
        self.assertFalse(concealed)
        self.assertIsNone(buffer.pop(1))

    def test_late_and_duplicate_packets_are_not_decoded(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(0))
        buffer.put(self.packet(0, 0.001))
        buffer.pop(0.04)
        buffer.pop(0.06)
        buffer.put(self.packet(2, 0.065))
        self.assertEqual(buffer.stats['duplicate'], 1)
        self.assertEqual(buffer.stats['late'], 1)

    def test_loss_has_bounded_tail(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(0))
        buffer.pop(0.04)
        for index in range(8):
            result = buffer.pop(0.06 + index * 0.01)
            self.assertTrue(result[2])
        self.assertTrue(result[1])
        self.assertIsNone(buffer.pop(1))

    def test_variable_packet_duration_and_empty_terminator(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(0, samples=2880))
        buffer.put(self.packet(6, samples=0, terminator=True))
        self.assertEqual(buffer.pop(0.04)[0].samples, 2880)
        self.assertIsNone(buffer.pop(0.099))
        self.assertTrue(buffer.pop(0.1)[1])

    def test_buffer_and_delay_are_bounded(self):
        buffer = JitterBuffer()
        for sequence in range(100):
            buffer.put(self.packet(sequence, sequence * 0.001, samples=480))
        self.assertLessEqual(len(buffer.packets), buffer.MAX_SPAN)
        buffer.clear()
        buffer.jitter = 10
        buffer.put(self.packet(100, 1))
        self.assertEqual(buffer.delay, buffer.MAX_DELAY)
        self.assertIsNone(buffer.pop(2))
        self.assertFalse(buffer.packets)

    def test_old_packet_after_terminator_does_not_restart_playback(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(10, terminator=True))
        buffer.pop(0.04)
        buffer.put(self.packet(10, 0.05, terminator=True))
        self.assertIsNone(buffer.pop(0.1))
        buffer.put(self.packet(0, 0.3, terminator=True))
        self.assertEqual(buffer.pop(0.4)[0].sequence, 0)

    def test_jitter_increases_next_burst_delay_within_limit(self):
        buffer = JitterBuffer()
        buffer.put(self.packet(0))
        buffer.put(self.packet(2, 0.035))
        buffer.pop(0.04)
        buffer.put(self.packet(4, 0.036, terminator=True))
        buffer.pop(0.06)
        buffer.pop(0.08)
        buffer.put(self.packet(0, 1))
        self.assertGreater(buffer.delay, buffer.MIN_DELAY)
        self.assertLessEqual(buffer.delay, buffer.MAX_DELAY)

    def test_independent_speakers_and_large_scheduler_stall(self):
        first, second = JitterBuffer(), JitterBuffer()
        first.put(self.packet(0))
        second.put(self.packet(100, 0.02))
        self.assertEqual(first.pop(0.04)[0].sequence, 0)
        self.assertIsNone(second.pop(0.04))
        self.assertEqual(second.pop(0.06)[0].sequence, 100)
        self.assertIsNone(first.pop(1))
        self.assertFalse(first.packets)


class BufferedDecodeTest(unittest.TestCase):
    def test_empty_terminator_ends_without_plc_decode(self):
        client = Mock(receive_jitter_buffer=True)
        with patch('pymumble_py3.soundqueue.opuslib.Decoder') as factory:
            decoder = factory.return_value
            decoder.decode.return_value = b'\x10\x00' * 960
            queue = SoundQueue(client)
            queue.jitter.put(Packet(b'audio', 0, 960, 0, False, 0))
            queue.jitter.put(Packet(b'', 2, 0, 0, True, 0.03))
            self.assertEqual(len(queue.playout(0.04)), 1)
            self.assertEqual(queue.playout(0.06), [])
            self.assertEqual(queue.playout(1), [])
            decoder.decode.assert_called_once_with(b'audio', 960)

    def test_real_opus_plc_produces_nonzero_audio_for_a_lost_packet(self):
        encoder = opuslib.Encoder(48000, 1, opuslib.APPLICATION_VOIP)
        client = Mock(receive_jitter_buffer=True)
        queue = SoundQueue(client)
        packets = []
        for index in range(6):
            samples = array('h', (int(8000 * math.sin(2 * math.pi * 220 *
                                                     (index * 960 + sample) / 48000))
                                  for sample in range(960)))
            packets.append(encoder.encode(samples.tobytes(), 960))
        with patch('time.monotonic', return_value=0):
            for index, audio in enumerate(packets):
                if index != 3:
                    queue.add(audio, index * 2, PYMUMBLE_AUDIO_TYPE_OPUS, 0,
                              index == 5)
        chunks = []
        for tick in range(16):
            chunks.extend(queue.playout(tick * 0.01))
        concealed = [chunk for chunk in chunks if chunk.concealed]
        self.assertEqual(len(concealed), 2)
        self.assertEqual(sum(len(chunk.pcm) for chunk in chunks), 6 * 1920)
        self.assertTrue(all(any(array('h', chunk.pcm)) for chunk in concealed))
        self.assertEqual(queue.playout(1), [])

    def test_plc_uses_same_decoder_and_marks_only_synthetic_audio(self):
        client = Mock(receive_jitter_buffer=True)
        with patch('pymumble_py3.soundqueue.opuslib.Decoder') as factory:
            decoder = factory.return_value
            decoder.decode.side_effect = lambda payload, count: b'\x10\x00' * count
            queue = SoundQueue(client)
            queue.jitter.put(Packet(b'first', 0, 960, 0, False, 0))
            queue.jitter.put(Packet(b'last', 4, 960, 0, True, 0.04))
            self.assertEqual(queue.playout(0.039), [])
            first = queue.playout(0.04)
            missing = queue.playout(0.06) + queue.playout(0.07)
            last = queue.playout(0.08)
        self.assertFalse(first[0].concealed)
        self.assertTrue(all(chunk.concealed for chunk in missing))
        self.assertFalse(last[0].concealed)
        self.assertEqual([call.args for call in decoder.decode.call_args_list],
                         [(b'first', 960), (b'', 480), (b'', 480), (b'last', 960)])
        decoder.reset_state.assert_called_once()
        self.assertEqual(last[0].pcm[-2:], b'\x00\x00')

    def test_protobuf_is_decoded_on_playout_not_arrival(self):
        client = Mumble('localhost', 'buffer-test')
        client.set_receive_sound(True)
        client.set_receive_buffer(True)
        client.init_connection()
        received = Mock()
        from .constants import PYMUMBLE_CLBK_SOUNDRECEIVED
        from . import mumble_pb2
        client.callbacks.set_callback(PYMUMBLE_CLBK_SOUNDRECEIVED, received)
        with patch('pymumble_py3.soundqueue.opuslib.Decoder') as factory:
            decoder = factory.return_value
            decoder.decode.return_value = b'\x10\x00' * 960
            client.users.update(mumble_pb2.UserState(session=7, name='1007'))
            audio = MumbleUDP_pb2.Audio(sender_session=7, frame_number=0,
                                       opus_data=b'encoded', is_terminator=True)
            with patch('pymumble_py3.soundqueue.get_nb_samples', return_value=960), \
                    patch('time.monotonic', return_value=0):
                client.sound_received_protobuf(audio.SerializeToString())
            decoder.decode.assert_not_called()
            received.assert_not_called()
            with patch('time.monotonic', return_value=0.04):
                client._play_received_audio()
            decoder.decode.assert_called_once_with(b'encoded', 960)
            received.assert_called_once()
            self.assertEqual(client.receive_buffer, b'')


if __name__ == '__main__':
    unittest.main()