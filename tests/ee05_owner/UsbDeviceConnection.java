package android.hardware.usb;

import java.io.ByteArrayOutputStream;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

public class UsbDeviceConnection {
    public final List<Integer> operations = new ArrayList<>();
    private byte[] pending = new byte[0], manifest;
    private final ByteArrayOutputStream elf = new ByteArrayOutputStream();
    public byte[] fingerprint = new byte[32];
    public boolean owned = false, lcd;
    public String descriptor;
    public String firmware = "0.5.36";
    public int epoch;
    int pendingAction;
    public int release, nerve;
    public int installed, generation = 5, rejectOp = -1;
    public final int boot = 49152;

    public int bulkTransfer(UsbEndpoint endpoint, byte[] bytes, int length, int timeout) {
        if (endpoint.in) {
            int count = pending.length;
            System.arraycopy(pending, 0, bytes, 0, count);
            pending = new byte[0];
            return count;
        }
        byte[] p = Arrays.copyOfRange(bytes, 6, length - 2);
        if (p[0] == 0x3e) {
            byte[] hello = new byte[18], ack = new byte[52];
            hello[0] = 1;
            byte[] board = (lcd ? "xiao147" : "xiaoee05").getBytes(StandardCharsets.US_ASCII);
            System.arraycopy(board, 0, hello, 1, board.length);
            System.arraycopy(p, 0, ack, 0, p.length);
            byte[] version = firmware.getBytes(StandardCharsets.US_ASCII);
            System.arraycopy(version, 0, ack, 17, version.length);
            enqueue(0x41, hello);
            enqueue(0x43, ack);
            return length;
        }
        if (p[0] == 0x3f) {
            if (descriptor != null) {
                byte[] text = descriptor.getBytes(StandardCharsets.UTF_8);
                enqueue(0x43, ByteBuffer.allocate(5 + text.length).put(p).put(text).array());
            }
            return length;
        }
        if (p[0] == 9) {
            byte[] status = new byte[21];
            status[0] = 8;
            status[6] = (byte)nerve;
            enqueue(0x41, status);
            return length;
        }
        if (p[0] != 0x31)
            throw new AssertionError("Unexpected opcode");
        ByteBuffer request = ByteBuffer.wrap(p).order(ByteOrder.LITTLE_ENDIAN);
        int op = Byte.toUnsignedInt(p[1]), id = Byte.toUnsignedInt(p[14]);
        operations.add(op);
        int status = op == rejectOp ? 5 : 0;
        if (lcd && (op == 9 || op == 20)) {
            ByteBuffer data = ByteBuffer.allocate(op == 9 ? 42 : 44).order(ByteOrder.LITTLE_ENDIAN);
            data.put((byte)0x31).put((byte)op).putInt(request.getInt(2)).putInt(boot);
            if (op == 20) data.putInt(generation).put((byte)1).putInt(10).put((byte)7).putInt(21);
            enqueue(0x41, data.array());
            return length;
        }
        if (op == 20) {
            ByteBuffer b = ByteBuffer.allocate(34).order(ByteOrder.LITTLE_ENDIAN);
            b.put((byte)0x31).put((byte)20).putInt(request.getInt(2)).putInt(boot).putInt(generation);
            for (int i=34; i<=37; i++)
                b.put((byte)i).putInt(i==37 ? release : 0);
            enqueue(0x41, b.array());
            return length;
        }
        if (op == 21) {
            ByteBuffer b = ByteBuffer.allocate(55).order(ByteOrder.LITTLE_ENDIAN);
            b.put((byte)0x31)
                .put((byte)21)
                .putInt(request.getInt(2))
                .putInt(boot)
                .putInt(generation)
                .put(new byte[6])
                .putShort((short)epoch)
                .put(fingerprint)
                .put((byte)(owned ? 1 : 0));
            enqueue(0x41, b.array());
            return length;
        }
        if (op == 22)
            pendingAction = id;
        if (op == 23) {
            if (pendingAction == id) {
                status = 6;
                pendingAction = -1;
            } else if (id == 1 || id == 2) {
                owned = id == 1;
                generation++;
                epoch++;
                try {
                    fingerprint = owned ? MessageDigest.getInstance("SHA-256").digest(
                                              Arrays.copyOfRange(p, 16, 107))
                                        : new byte[32];
                } catch (Exception e) {
                    throw new RuntimeException(e);
                }
            } else if (id == 34 || id == 37) {
                manifest = Arrays.copyOfRange(p, 106, p.length);
                elf.reset();
            }
        }
        if (op != 0 && op != 23 && (request.getInt(6) != boot || request.getInt(10) != generation))
            throw new AssertionError("Wrong boot or generation");
        if (status == 0 && op == 4) {
            manifest = Arrays.copyOfRange(p, 15, p.length);
            elf.reset();
        }
        if (status == 0 && op == 5)
            elf.write(p, 15, p.length - 15);
        if (status == 0 && op == 6) {
            byte[] image = elf.toByteArray();
            try {
                if (ByteBuffer.wrap(manifest).order(ByteOrder.LITTLE_ENDIAN).getInt() !=
                        image.length ||
                    !MessageDigest.isEqual(Arrays.copyOfRange(manifest, 8, 40),
                                           MessageDigest.getInstance("SHA-256").digest(image)))
                    throw new AssertionError("Transferred bytes mismatch");
            } catch (java.security.NoSuchAlgorithmException error) {
                throw new AssertionError(error);
            }
            generation++;
            if (id == 37) release = ByteBuffer.wrap(manifest).order(ByteOrder.LITTLE_ENDIAN).getInt(4);
            installed |= 1 << (id - 32);
        }
        byte[] reply = new byte[20];
        ByteBuffer.wrap(reply)
            .order(ByteOrder.LITTLE_ENDIAN)
            .put((byte)0x31)
            .put((byte)op)
            .putInt(request.getInt(2))
            .put((byte)status)
            .putInt(boot)
            .putInt(generation)
            .put((byte)0)
            .put((byte)(4 | (installed << 3)))
            .put((byte)Integer.bitCount(installed))
            .put((byte)7)
            .put((byte)((installed >> 5) & 1));
        if (lcd) {
            reply[16] = 32;
            reply[17] = 2;
            reply[18] = 8;
            reply[19] = 1;
        }
        enqueue(0x41, reply);
        return length;
    }
    private void enqueue(int type, byte[] payload) {
        byte[] frame = ByteBuffer.allocate(payload.length + 8)
                           .order(ByteOrder.LITTLE_ENDIAN)
                           .put((byte)0x62)
                           .put((byte)0x6f)
                           .put((byte)1)
                           .put((byte)type)
                           .putShort((short)payload.length)
                           .put(payload)
                           .array();
        int crc = 65535;
        for (int i = 0; i < frame.length - 2; i++) {
            crc ^= Byte.toUnsignedInt(frame[i]) << 8;
            for (int bit = 0; bit < 8; bit++)
                crc = ((crc & 32768) != 0 ? (crc << 1) ^ 0x1021 : crc << 1) & 65535;
        }
        ByteBuffer.wrap(frame)
            .order(ByteOrder.LITTLE_ENDIAN)
            .putShort(frame.length - 2, (short)crc);
        int old = pending.length;
        pending = Arrays.copyOf(pending, old + frame.length);
        System.arraycopy(frame, 0, pending, old, frame.length);
    }
}
