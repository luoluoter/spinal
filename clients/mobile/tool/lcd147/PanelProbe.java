import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyPairGenerator;
import java.security.spec.ECGenParameterSpec;
import java.util.Base64;
import org.body.body_mobile.PanelPackage;

class PanelProbe {
    public static void main(String[] args) throws Exception {
        var fresh = new java.util.HashMap<String, Object>();
        fresh.put("board", "xiao147");
        fresh.put("slot", 7);
        fresh.put("trusted", true);
        fresh.put("release", 41L);
        for (String key : new String[]{"device", "generation", "build", "boot", "epoch", "digest", "publisher"})
            fresh.put(key, key);
        var plan = new java.util.HashMap<>(fresh);
        plan.put("release", 41);
        if (PanelPackage.INSTANCE.nextRelease(plan, fresh, false) != 42L) throw new AssertionError();
        for (String key : fresh.keySet()) {
            var swapped = new java.util.HashMap<>(fresh);
            swapped.put(key, "changed");
            reject(plan, swapped);
        }
        fresh.put("trusted", false);
        reject(fresh, fresh);
        if (PanelPackage.INSTANCE.nextRelease(fresh, fresh, true) != 42L) throw new AssertionError();
        var keys = KeyPairGenerator.getInstance("EC");
        keys.initialize(new ECGenParameterSpec("secp256r1"));
        var elf = Files.readAllBytes(Path.of(args[0]));
        System.out.println(PanelPackage.INSTANCE.share(keys.generateKeyPair(), "a".repeat(64),
            42L, elf, Base64.getEncoder()::encodeToString));
    }

    private static void reject(java.util.Map<String,Object> plan, java.util.Map<String,Object> fresh) {
        try {
            PanelPackage.INSTANCE.nextRelease(plan, fresh, false);
        } catch (IllegalStateException expected) {
            return;
        }
        throw new AssertionError("Unexpected permission to install");
    }
}
