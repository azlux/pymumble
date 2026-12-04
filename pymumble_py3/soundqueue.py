# -*- coding: utf-8 -*-
import time
from array import array
import math
from threading import Lock
from collections import deque

from . import opuscompat
import opuslib
from opuslib.api.decoder import get_nb_samples

from .jitterbuffer import JitterBuffer, Packet

from .constants import *


class SoundQueue:
    """
    Per user storage of received audio frames
    Takes care of the decoding of the received audio
    """
    def __init__(self, mumble_object):
        self.mumble_object = mumble_object
        
        self.queue = deque()
        self.start_sequence = None
        self.start_time = None

        self.receive_sound = True
        self.jitter = JitterBuffer()
        self.buffered = getattr(mumble_object, 'receive_jitter_buffer', False) is True
        self._fade_in = True
        
        self.lock = Lock()
        
        # to be sure, create every supported decoders for all users
        # sometime, clients still use a codec for a while after server request another...
        self.decoders = {
                    PYMUMBLE_AUDIO_TYPE_OPUS: opuslib.Decoder(PYMUMBLE_SAMPLERATE, 1)
        }

    def set_receive_sound(self, value):
        """Define if received sounds must be kept or discarded in this specific queue (user)"""
        if value:
            self.receive_sound = True
        else:
            self.receive_sound = False
            with self.lock:
                self.jitter.clear()
                self.queue.clear()

    def add(self, audio, sequence, type, target, is_terminator=False):
        """Add a new audio frame to the queue, after decoding"""
        if not self.receive_sound:
            return None

        if self.buffered:
            self._buffer_packet(audio, sequence, type, target, is_terminator)
            return None

        if not audio:
            return None
        
        self.lock.acquire()
        
        try:
            pcm = self.decoders[type].decode(audio, PYMUMBLE_READ_BUFFER_SIZE)

            if not self.start_sequence or sequence <= self.start_sequence:
                # New sequence started
                self.start_time = time.time()
                self.start_sequence = sequence
                calculated_time = self.start_time
            else:
                # calculating position in current sequence
                calculated_time = self.start_time + (sequence - self.start_sequence) * PYMUMBLE_SEQUENCE_DURATION

            newsound = SoundChunk(pcm, sequence, len(pcm), calculated_time, type, target)
            newsound.is_terminator = is_terminator

            if not self.mumble_object.callbacks.get_callback(PYMUMBLE_CLBK_SOUNDRECEIVED):
                self.queue.appendleft(newsound)

                if len(self.queue) > 1 and self.queue[0].time < self.queue[1].time:
                    # sort the audio chunk if it came out of order
                    cpt = 0
                    while cpt < len(self.queue) - 1 and self.queue[cpt].time < self.queue[cpt+1].time:
                        tmp = self.queue[cpt+1]
                        self.queue[cpt+1] = self.queue[cpt]
                        self.queue[cpt] = tmp

            self.lock.release()
            return newsound
        except KeyError:
            self.lock.release()
            self.mumble_object.Log.error("Codec not supported (audio packet type {0})".format(type))
        except Exception as e:
            self.lock.release()
            self.mumble_object.Log.error("error while decoding audio. sequence:{seq}, type:{type}. {error}".format(seq=sequence, type=type, error=str(e)))

    def _buffer_packet(self, audio, sequence, codec, target, terminator):
        try:
            with self.lock:
                decoder = self.decoders[codec]
                samples = get_nb_samples(decoder.decoder_state, audio, len(audio)) if audio else 0
                if samples < 0 or samples > 5760 or samples % 480:
                    return
                if not samples and not terminator:
                    return
                self.jitter.put(Packet(audio, sequence, samples, target,
                                       terminator, time.monotonic()))
        except (KeyError, opuslib.OpusError, ValueError) as error:
            self.mumble_object.Log.debug('Invalid buffered audio: %s', error)

    def playout(self, now):
        chunks = []
        if not self.buffered or not self.receive_sound:
            return chunks
        with self.lock:
            while True:
                result = self.jitter.pop(now)
                if result is None:
                    break
                packet, ending, concealed = result
                decoder = self.decoders[PYMUMBLE_AUDIO_TYPE_OPUS]
                if self.jitter.reset_decoder:
                    decoder.reset_state()
                    self.jitter.reset_decoder = False
                    self._fade_in = True
                if not packet.samples:
                    continue
                try:
                    pcm = decoder.decode(packet.audio, packet.samples)
                except opuslib.OpusError:
                    pcm = decoder.decode(b'', packet.samples)
                    concealed = True
                if self._fade_in or ending:
                    samples = array('h', pcm)
                    count = min(480, len(samples))
                    for index in range(count):
                        gain = math.sin(index * math.pi / (2 * count))
                        if self._fade_in:
                            samples[index] = int(samples[index] * gain)
                        if ending:
                            offset = len(samples) - index - 1
                            samples[offset] = int(samples[offset] * gain)
                    pcm = samples.tobytes()
                self._fade_in = False
                chunk = SoundChunk(pcm, packet.sequence, len(pcm), now,
                                   PYMUMBLE_AUDIO_TYPE_OPUS, packet.target,
                                   timestamp=time.time() - max(0, now - packet.arrival))
                chunk.is_terminator = ending
                chunk.concealed = concealed
                chunks.append(chunk)
                if not self.mumble_object.callbacks.get_callback(PYMUMBLE_CLBK_SOUNDRECEIVED):
                    self.queue.appendleft(chunk)
        return chunks

    def is_sound(self):
        """Boolean to check if there is a sound frame in the queue"""
        if len(self.queue) > 0:
            return True
        else:
            return False
        
    def get_sound(self, duration=None):
        """Return the first sound of the queue and discard it"""
        self.lock.acquire()

        if len(self.queue) > 0:
            if duration is None or self.first_sound().duration <= duration:
                result = self.queue.pop() 
            else:
                result = self.first_sound().extract_sound(duration)
        else:
            result = None

        self.lock.release()
        return result
    
    def first_sound(self):
        """Return the first sound of the queue, but keep it"""
        if len(self.queue) > 0:
            return self.queue[-1]
        else:
            return None
        

class SoundChunk:
    """
    Object that contains the actual audio frame, in PCM format"""    
    def __init__(self, pcm, sequence, size, calculated_time, type, target, timestamp=time.time()):
        self.timestamp = timestamp  # measured time of arrival of the sound 
        self.time = calculated_time  # calculated time of arrival of the sound (based on sequence)
        self.pcm = pcm  # audio data
        self.sequence = sequence  # sequence of the packet
        self.size = size  # size
        self.duration = float(size) / 2 / PYMUMBLE_SAMPLERATE  # duration in sec
        self.type = type  # type of the audio (codec)
        self.target = target  # target of the audio
        self.is_terminator = False
        self.concealed = False
        
    def extract_sound(self, duration):
        """Extract part of the chunk, leaving a valid chunk for the remaining part"""
        size = int(duration*2*PYMUMBLE_SAMPLERATE)
        result = SoundChunk(
                        self.pcm[:size],
                        self.sequence,
                        size,
                        self.time,
                        self.type,
                        self.target,
                        self.timestamp
                        )
        
        self.pcm = self.pcm[size:]
        self.duration -= duration
        self.time += duration
        self.size -= size
        
        return result
