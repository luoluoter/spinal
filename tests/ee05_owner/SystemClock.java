package android.os;
public class SystemClock {
    private static long now = 100;
    public static long elapsedRealtime() {
        return ++now;
    }
}
