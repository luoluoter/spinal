"""EE05 Body frame stream over the encrypted BLE GATT service."""
import asyncio
from threading import Condition, Thread


SERVICE = "467a40a0-bda9-4dda-95b2-f4a1bbcd1010"
RX = "467a40a0-bda9-4dda-95b2-f4a1bbcd1011"
TX = "467a40a0-bda9-4dda-95b2-f4a1bbcd1012"
MAX_WRITE_SIZE = 180
READ_BUFFER_LIMIT = 65536


class BleStream:
    write_with_response = True

    def __init__(self, address, write_size=20):
        self.incoming = bytearray()
        self.ready = Condition()
        self.disconnected = False
        self.write_size = write_size
        self.client = None
        self.loop = asyncio.new_event_loop()
        self.thread = Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        try:
            self.run(self.connect(address), timeout=12)
        except BaseException:
            self.close()
            raise

    def run(self, operation, timeout):
        future = asyncio.run_coroutine_threadsafe(operation, self.loop)
        try:
            return future.result(timeout)
        except TimeoutError:
            future.cancel()
            raise

    async def connect(self, address):
        from bleak import BleakClient

        self.client = BleakClient(address, disconnected_callback=self.on_disconnect, timeout=12)
        await self.client.connect()
        await self.client.pair()
        rx = self.client.services.get_characteristic(RX)
        if rx is None:
            raise OSError("EE05 BLE receive characteristic unavailable")
        if "read" in rx.properties:
            limit = await self.client.read_gatt_char(rx)
            if len(limit) != 1 or limit[0] < 20:
                raise OSError("EE05 BLE returned an invalid write limit")
            self.write_size = min(MAX_WRITE_SIZE, limit[0])
        await self.client.start_notify(TX, self.receive)
        # 通知回调就绪后再请设备发送 HELLO。
        await self.client.write_gatt_char(RX, b"\x00", response=True)

    def receive(self, characteristic, data):
        with self.ready:
            if len(self.incoming) + len(data) <= READ_BUFFER_LIMIT:
                self.incoming.extend(data)
            else:
                self.disconnected = True
            self.ready.notify_all()

    def on_disconnect(self, client):
        with self.ready:
            self.disconnected = True
            self.ready.notify_all()

    def read(self, length):
        with self.ready:
            self.ready.wait_for(lambda: self.incoming or self.disconnected, timeout=0.1)
            if self.disconnected:
                raise OSError("EE05 BLE session ended")
            data = bytes(self.incoming[:length])
            del self.incoming[:length]
            return data

    async def send(self, data):
        for start in range(0, len(data), self.write_size):
            await self.client.write_gatt_char(RX, data[start:start + self.write_size], response=True)

    def write(self, data):
        try:
            self.run(self.send(data), timeout=8)
        except Exception as error:
            raise OSError(f"EE05 BLE write failed: {error}") from error

    def close(self):
        if self.loop.is_closed():
            return
        try:
            if self.client and self.client.is_connected:
                self.run(self.client.disconnect(), timeout=3)
        except Exception:
            pass
        finally:
            self.on_disconnect(self.client)
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()
