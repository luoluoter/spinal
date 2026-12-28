import android.hardware.usb.*;
import java.nio.file.*;
import java.util.*;
import org.body.body_mobile.*;
import org.json.JSONObject;
class OwnerTest {
    static void checkPlan(String version, boolean allowed) {
        var usb = new UsbDeviceConnection();
        usb.firmware = version;
        var session = new Lcd147Session(usb, new UsbEndpoint(true), new UsbEndpoint(false),
                                        () -> true, () -> true);
        session.tick(false);
        try {
            var plan = session.inkPlan(0, "");
            if (!allowed || !plan.get("version").equals(version)) throw new AssertionError(plan);
        } catch (IllegalStateException ex) {
            if (allowed || !ex.getMessage().contains("不支持本地实验")) throw ex;
        }
    }

    public static void main(String[] a) throws Exception {
        String source = Files.readString(Path.of("port/xiao_s3_ee05/version.txt")).trim();
        if (!source.equals(InkVersion.SOURCE_BASE)) throw new AssertionError(source);
        for (String v : List.of("0.5.30", "0.5.35", "0.5.36", source)) checkPlan(v, true);
        for (String v : List.of("0.5.10", "0.5.29", "0.5.37", "0.5.36-rc2", source + "x",
                                "0.5.36-l0123456789ab")) checkPlan(v, false);
        InkVersion.INSTANCE.requireUpgrade("0.5.35", source);
        InkVersion.INSTANCE.requireUpgrade(source, "0.5.36");
        InkVersion.INSTANCE.requireUpgrade("0.5.36", "0.5.37");
        for (String[] pair : List.of(new String[]{source, source}, new String[]{"0.5.36", source},
                new String[]{source, "0.5.35"}, new String[]{"0.5.36-rc2", "0.5.37"},
                new String[]{source, "0.5.36-l0123456789ab"}, new String[]{"0.5.36", "0.5.36-rc2"})) {
            try {
                InkVersion.INSTANCE.requireUpgrade(pair[0], pair[1]);
                throw new AssertionError(Arrays.toString(pair));
            } catch (IllegalStateException expected) {}
        }
        System.out.println("EE05 source and pilot USB versions, unknown builds and downgrade protection PASS");
        for (int mode = 0; mode < 3; mode++) {
            var lcd = new UsbDeviceConnection();
            lcd.lcd = true;
            if (mode != 0)
                lcd.descriptor = Files.readString(Path.of(a[1])).replace("lcd147", mode == 1 ? "lcd147" : "ee05");
            var panel = new Lcd147Session(lcd, new UsbEndpoint(true), new UsbEndpoint(false),
                                         () -> true, () -> true);
            try {
                panel.tick(true);
                if (mode == 2) throw new AssertionError("foreign descriptor accepted");
            } catch (IllegalArgumentException expected) {
                if (mode != 2) throw expected;
                continue;
            }
            var state = panel.applicationVersions();
            if (!state.get("installed").equals(List.of(1,7)) ||
                !state.get("firmwareBuild").equals("00".repeat(32)) ||
                (mode==1 && !state.get("releases").equals(Map.of("1",10L,"7",21L))) ||
                (mode==0 && lcd.operations.contains(20))) throw new AssertionError(state);
            try {
                panel.install(1,new byte[100],new byte[50],lcd.boot,lcd.generation-1);
                throw new AssertionError("stale generation accepted");
            } catch(IllegalStateException expected) {
                if(lcd.operations.contains(4)) throw new AssertionError("started stale write");
            }
        }
        System.out.println("LCD147 legacy, device descriptor, build, two releases, mismatch and stale write PASS");
        var usb = new UsbDeviceConnection();
        var s = new Lcd147Session(usb, new UsbEndpoint(true), new UsbEndpoint(false),
                                  () -> true, () -> true);
        s.tick(false);
        var phone = java.security.KeyPairGenerator.getInstance("EC");
        phone.initialize(256);
        var keys = phone.generateKeyPair();
        if (!s.inkPlan(0, "").get("version").equals("0.5.36")) throw new AssertionError();
        usb.nerve = 1;
        try {
            s.inkPlan(0, "");
            throw new AssertionError();
        } catch (IllegalStateException expected) {}
        usb.nerve = 0;
        var b = new JSONObject(Files.readString(Path.of(a[0])));
        var meta = b.getJSONObject("metadata").toMap();
        var key = Base64.getDecoder().decode(b.getString("publisher"));
        var sig = Base64.getDecoder().decode(b.getString("signature"));
        var elf = Base64.getDecoder().decode(b.getString("elf"));
        var m = Base64.getDecoder().decode(b.getString("manifest"));
        OwnerBundle.INSTANCE.verify(34, key, elf, m, b.getString("id"), meta, sig);
        for (byte[] field : new byte[][] {elf, m, sig}) {
            field[18] ^= 1;
            try {
                OwnerBundle.INSTANCE.verify(34, key, elf, m, b.getString("id"), meta, sig);
                throw new AssertionError();
            } catch (Exception expected) {
            }
            field[18] ^= 1;
        }
        meta.put("firmware", "0.0.0");
        try {
            OwnerBundle.INSTANCE.verify(34, key, elf, m, b.getString("id"), meta, sig);
            throw new AssertionError();
        } catch (Exception expected) {
        }
        String dev = "000000000000";
        var claim = s.ownerAction(1, usb.boot, 0, dev, 34, key, elf, m);
        if (!Boolean.TRUE.equals(claim.get("owned")))
            throw new AssertionError(claim);
        usb.operations.clear();
        s.ownerAction(4, usb.boot, 1, dev, 34, key, elf, m);
        if (usb.operations.contains(22) || !usb.operations.contains(6))
            throw new AssertionError(usb.operations);
        System.out.println("same owner " + usb.operations);
        usb.operations.clear();
        usb.fingerprint[0] ^= 1;
        s.ownerAction(4, usb.boot, 1, dev, 34, key, elf, m);
        if (usb.operations.contains(4) || !usb.operations.contains(22) ||
            !usb.operations.contains(6))
            throw new AssertionError(usb.operations);
        System.out.println("guest " + usb.operations);
        s.ownerAction(2, usb.boot, 1, dev, 0, key, elf, m);
        if (usb.owned)
            throw new AssertionError();
        try {
            s.ownerAction(3, usb.boot, 1, dev, 0, key, elf, m);
            throw new AssertionError();
        } catch (IllegalStateException expected) {
        }
        if (!Boolean.TRUE.equals(
                s.ownerAction(3, usb.boot, 2, dev, 0, key, elf, m).get("resetPending")))
            throw new AssertionError();
        var fp = java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(keys.getPublic().getEncoded()));
        var plan = s.inkPlan(37, fp);
        if (!"bind".equals(plan.get("policy"))) throw new AssertionError(plan);
        s.installInk(plan, keys, elf);
        int first = usb.release;
        if (first == 0) throw new AssertionError();
        try {
            s.installInk(plan, keys, elf);
            throw new AssertionError();
        } catch (IllegalStateException expected) {}
        var next = s.inkPlan(37, fp);
        if (!"owner".equals(next.get("policy"))) throw new AssertionError(next);
        s.installInk(next, keys, elf);
        if (usb.release != first+1) throw new AssertionError();
        System.out.println("USB plan, Wi-Fi rejection, bind, sign, stale plan, version increment verified");
        System.out.println(
            "verified bundle, tamper checks, claim, unbind, stale epoch, reset pending");
    }
}
