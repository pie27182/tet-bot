"""What the bot says to a server: the messages of hgwire, and the lines of the account service."""

import asyncio
import json
import secrets

import hgwire
from hgwire import pack
from hgwire.wire import Wire as Frames
from hgwire.wire import read

TIMEOUT = 8
SHARED_BAG = "tet4-bag-v1"


def offer_piece_seed():
    return list(b"T4Q?" + secrets.token_bytes(4))


def confirmed_piece_seed(cells):
    if len(cells) != 8 or bytes(cells[:4]) != b"T4Q!":
        return None
    return int.from_bytes(bytes(cells[4:]), "little")


class Failure(Exception):
    """An operation the server or bot refused."""


async def require(awaitable):
    return await asyncio.wait_for(awaitable, TIMEOUT)


class Wire(Frames):
    @classmethod
    async def open(cls, host, port):
        wire = cls(*await require(asyncio.open_connection(host, port)))
        try:
            await require(wire.join())
        except BaseException:
            wire.close()
            raise
        return wire

    def close(self):
        self.writer.close()

    def say(self, name, **fields):
        self.send(pack(name, **fields))

    async def events(self):
        while (batch := await self.receive()) is not None:
            for message in batch:
                if message.name:
                    yield message.name, message.fields

    async def ask(self, events, answer, name, **fields):
        self.say(name, **fields)

        async def receive():
            async for event, body in events:
                if event == answer:
                    return body
            raise Failure(f"The connection closed before {answer}.")
        return await require(receive())


def check(reply):
    if getattr(reply, "result", "") or getattr(reply, "login_result", 0):
        raise Failure(getattr(reply, "error", "") or "The server refused the request.")


def send_json(writer, **request):
    writer.write(json.dumps(request).encode() + b"\n")


async def json_request(host, tls, **request):
    reader, writer = await require(asyncio.open_connection(host, 10455, ssl=tls))
    try:
        send_json(writer, **request)
        reply = json.loads(await require(reader.readline()))
        if not reply["ok"]:
            raise Failure(reply["error"])
        return reader, writer, reply
    except BaseException:
        writer.close()
        raise


async def log_in(hosts, tls, **request):
    """At the first server that is there: its address, and its reply."""
    for host in hosts:
        try:
            _, writer, reply = await json_request(host, tls, **request)
        except (OSError, TimeoutError, ValueError):
            if host == hosts[-1]:
                raise
        else:
            writer.close()
            return host, reply


async def directory(host, number=None):
    """The channel with this number; without one that of this server, or the first."""
    reader, writer = await require(asyncio.open_connection(host, 15000))
    try:
        writer.write(hgwire.frame(pack("CDS_ReqSelect", transaction=1, table="Channel")))
        reply, = hgwire.unframe(await require(read(reader)))
        if reply.name != "CDS_AnsSelect" or reply.fields.error:
            raise Failure("The directory did not return a channel list.")
        rows = [row for row in reply.fields.rows if row[0] == "TET4"
                and (number is None or row[2].endswith(f"{number:03}"))]
        for _, arena, channel, address, port, *_ in sorted(rows, key=lambda row: row[3] != host):
            return arena, channel, address or host, int(port)
        raise Failure(f"Channel {number} was not advertised.")
    finally:
        writer.close()
