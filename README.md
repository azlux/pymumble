# Important Announcement
Hello everyone,
I don't know what to do with this project.

First, let's look at the problems and possible solutions:
1. I don't use mumble anymore, working on a bot you don't use leads to a lack of testing and motivation.
2. I don't code like I used to, my hobbies have changed, I maintain stuff I still use, but no real coding anymore.
3. pymumble isn't asynchronous. Many workarounds/patches were used to avoid freezing. Even now the latency increase with connexion time because of this.

Even if the asyncio needs a complete rewrite, I'm looking for maintainers.

Mumble teams is working on a mumble librairy, I hope it will replace this projet.
Until that time, I don't archive this project.

It was really fun, thank you all for your support!

See you in space, cowboy.

-- Azlux

-----

# PYMUMBLE python library

## Description
This library acts as a mumble client, connecting to a murmur server, exchanging states and audio.

### 可选接收抖动缓冲与 Opus PLC

在 `set_receive_sound(True)` 后、`start()` 前调用 `set_receive_buffer(True)`。
默认关闭，保留原有立即解码 API；启用后，编码包按每位用户独立缓存，
`SOUNDRECEIVED` 改为由 Mumble 主循环在播放期限到达时触发，而不是收包时立即触发。
无回调时仍可使用用户的 `sound.get_sound()` 取出就绪 PCM。

这是无额外原生库的 Python 有界缓冲，不是 Speex 的等价实现。发话起始缓冲为 40–100 ms，
根据到包时间波动在下一轮发话时调整；句中不变速。连续缺包最多调用 Opus PLC 80 ms 后淡出停止。
支持 10 ms 整数倍、最高 120 ms 的 Opus 包；迟到、重复及超过 240 ms 窗口的包丢弃。
当前完整停话标记支持针对 Mumble 1.5 protobuf 音频路径，旧格式没有停话元数据时依靠缺包上限停止。
发送端不再把暂时空的实时 PCM 队列视为停话；空闲至少 40 ms（或两个包时长）后，
向最后一包的目标发送一次独立停话标记，避免逐帧输入被拆成多轮发话。

`SoundChunk.concealed` 表示本次 PCM 由 PLC 合成，转发器应避免再次发送；
`SoundChunk.is_terminator` 表示本次播放结束。每位用户的 `sound.jitter.stats` 保存收到、迟到、
重复、隐藏时间片和调度超时重置的计数；隐藏时间片单位为 10 ms。
缓冲与解码随连接重建，调用 `sound.set_receive_sound(False)` 会清理该用户的待播数据。

运行 `python -m unittest pymumble_py3.test_soundqueue -v` 可验证实际 Opus PLC 与可控时钟下的边界行为。

[![Build Status](https://ci.azlux.fr/api/badges/azlux/pymumble/status.svg)](https://ci.azlux.fr/azlux/pymumble)

The wiki/API explanation is [HERE](https://github.com/azlux/pymumble/blob/pymumble_py3/API.md).

## Installing/Getting started

### Requirements

**`libopus` is a mandatory OS library when sending and receiving audio**. Please refer to your package manager to install it.

### With pip

- `pip install pymumble`
- You need to `import pymumble_py3 as pymumble` into your code.

[![PyPI version](https://badge.fury.io/py/pymumble.svg)](https://badge.fury.io/py/pymumble)   Deployment script is available [here](https://packages.azlux.fr/scripts/pymumble.txt)

### With git

- `git clone https://github.com/azlux/pymumble.git`
- `pip3 install -r requirements.txt`
- You need to `import pymumble.pymumble_py3 as pymumble` into your code.
- It's will be the same if you use a git sub-module

## CHANGELOG

The changelog is available on the release note.

## Applications list using `pymumble`

For client application examples, you can check this list :
- [Botamusique](https://github.com/azlux/botamusique)
- [MumbleRadioPlayer](https://github.com/azlux/MumbleRadioPlayer) (archived)
- [Abot](https://github.com/ranomier/pymumble-abot)
- [MumbleRecbot](https://github.com/Robert904/mumblerecbot) (deprecated)

## Features

### Currently implemented:
- Compatible with Mumble 1.3 and normally until 1.2.2
- Support OPUS. Speex is not supported
- Receive and send audio, get users and channels status
- Set properties for users (mute, comments, etc.) and go to a specific channel
- Kick and ban users
- Callback mechanism to react on server events
- Manage the blobs (images, long comments, etc.)
- Can send text messages to user and channel
- Ping statistics
- Audio targets (whisper, etc.)
- Read ACL groups
- Encrypted UDP audio with automatic TCP tunneling fallback

### What is missing:

>  I don't need these features, so if you want one, open an issue and I will work on it.

- Some server management features (user creation, editing ACLs, etc.)
- Positioning is not managed, but it should be easy to add
- Probably a lot of other small features
- **WONTFIX** The **Python 2** version is available in the [master branch](https://github.com/azlux/pymumble/tree/master). It's working! But since we have moved on to Python 3, the Python 2 version will not receive future improvements.

## Architecture

The library is based on the Mumble object, which a thread. When started, it will try
to connect to the server and start exchanging the connection messages.
This thread implements a loop which takes care of the pings, sends commands to the server,
checks for incoming messages including audio, and checks for audio to be sent out.
The rate of this loop is controlled by how long it will wait for an incoming message before continuing.

You can check if the thread is alive with `mumble_object.is_alive()`.
The Mumble thread will stop if it disconnects from the server.
This can be useful if you need to restart the thread when using a supervisor.

## License
See the [License GPL file](./LICENSE)
If needed, Pymumble can be used and ship with another (permissive) license like the MIT or BSD one.

## Thanks

- [@raylu](https://github.com/raylu) for making `pymumble` speak into channels
- [@schlarpc](https://github.com/schlarpc) for fixes on buffer
- [@Robert904](https://github.com/Robert904) for the inital pymumble implementation

This library is a fork of a fork of a fork (initial from https://github.com/Robert904/pymumble).
But we will try to make `pymumble` better.
So I consider this fork (the [@Azlux](https://github.com/azlux/pymumble) one) the current live fork of `pymumble`.

## 该分支的更新
该分支为适应 cerulean aviation network 的使用而创建，已增加 Mumble 1.5+ 原生 UDP 音频传输支持。
客户端会使用 CryptSetup 下发的 OCB-AES128 密钥发送加密 UDP Ping；收到回显后才切换语音到 UDP，
UDP 不可用或超时则自动回退到 TCP tunnel，并持续探测以便恢复 UDP。UDP 音频和 Ping 使用
`MumbleUDP.Audio`、`MumbleUDP.Ping` protobuf 格式。

默认构造函数会启用 UDP 自动探测。需要强制使用 TCP tunnel 时传入 `udp=False`：

```python
mumble = Mumble('server.example.com', 'bot', udp=False)
```
