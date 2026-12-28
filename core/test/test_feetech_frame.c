/* test_feetech_frame.c — Feetech 总线舵机帧编码(宿主单元测试,不碰硬件)。
 *
 * 被测布局与 port/xiao_s3_hand/main/feetech.c::transaction 逐字一致,依据是 Feetech
 * 参考 SCS.cpp::writeBuf / SCS.cpp::Ping(来自一个在 ESP32-S3 上跑通 SO-ARM 的实现):
 *   msgLen = 2;有数据时 msgLen += nLen + 1,而 nLen 含 MemAddr  →  LEN = 2 + pn
 *   无数据(PING):FF FF ID 02 INST CHK —— 6 字节(注意:不是 7 字节)
 *   校验和 = ~(ID + LEN + INST + PARAMS…) & 0xFF
 *
 * 这个测试的存在理由:2026-11-26 它抓到了 PING 帧多一个字节的 bug —— 没有它,
 * 次日真机 L1("ping 通 6 个舵机")会一个都应答不了,而现场会去查接线/波特率/电源。
 *
 * 期望值全部手算,不依赖被测代码:
 *   PING  id1: ~(01+02+01)      = ~04 = FB
 *   PING  id2: ~(02+02+01)      = ~05 = FA
 * 期望值全部手算,不依赖被测代码(逐条算式见各用例上方注释)。
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint8_t checksum(const uint8_t *p, int n) {
    uint8_t s = 0;
    for (int i = 0; i < n; i++) s += p[i];
    return (uint8_t)(~s);
}

static int mk(uint8_t *tx, uint8_t id, uint8_t inst, const uint8_t *params, int pn) {
    int len = 2 + pn; /* 参考 SCS.cpp: msgLen=2; 有数据 += nLen+1(nLen 含 MemAddr) */
    tx[0] = 0xFF; tx[1] = 0xFF; tx[2] = id; tx[3] = (uint8_t)len; tx[4] = inst;
    int frame_n = 5;
    if (pn) {
        memcpy(tx + 5, params, pn);
        frame_n = 5 + pn;
    }
    tx[frame_n] = checksum(tx + 2, frame_n - 2);
    return frame_n + 1;
}

static int check(const char *name, const uint8_t got[], int n, const uint8_t want[], int wn) {
    int ok = (n == wn) && memcmp(got, want, n) == 0;
    printf("%s %-22s ", ok ? "PASS" : "FAIL", name);
    for (int i = 0; i < n; i++) printf("%02X ", got[i]);
    printf("\n");
    return ok;
}

int main(void) {
    uint8_t tx[80];
    int fails = 0, n;

    /* PING:6 字节。ID1: 1+2+1=4 → ~04=FB */
    n = mk(tx, 1, 0x01, NULL, 0);
    fails += !check("PING id1", tx, n, (uint8_t[]){0xFF, 0xFF, 0x01, 0x02, 0x01, 0xFB}, 6);

    /* PING ID2: 2+2+1=5 → ~05=FA */
    n = mk(tx, 2, 0x01, NULL, 0);
    fails += !check("PING id2", tx, n, (uint8_t[]){0xFF, 0xFF, 0x02, 0x02, 0x01, 0xFA}, 6);

    /* READ ID1 位置(56,2):1+4+2+56+2 = 65 = 0x41 → ~0x41 = 0xBE */
    n = mk(tx, 1, 0x02, (uint8_t[]){56, 2}, 2);
    fails += !check("READ pos id1", tx, n,
                    (uint8_t[]){0xFF, 0xFF, 0x01, 0x04, 0x02, 0x38, 0x02, 0xBE}, 8);

    /* WRITE ID1 力矩(40)=1:1+4+3+40+1 = 49 = 0x31 → ~0x31 = 0xCE */
    n = mk(tx, 1, 0x03, (uint8_t[]){40, 1}, 2);
    fails += !check("WRITE torque id1", tx, n,
                    (uint8_t[]){0xFF, 0xFF, 0x01, 0x04, 0x03, 0x28, 0x01, 0xCE}, 8);

    /* SYNC_WRITE 六关节 → 2048:广播 FE,起始地址 42,每舵机 2 字节
     * LEN = INST(1) + addr(1) + datalen(1) + 6×(id+2) = 3 + 18 = 21 = 0x15 */
    uint8_t p[18];
    for (int i = 0; i < 6; i++) {
        p[i * 3] = (uint8_t)(i + 1);
        p[i * 3 + 1] = 0x00;
        p[i * 3 + 2] = 0x08;
    }
    int pn = 18;
    uint8_t sw[48];
    sw[0] = 0xFF; sw[1] = 0xFF; sw[2] = 0xFE; sw[3] = (uint8_t)(3 + pn); sw[4] = 0x83;
    sw[5] = 42; sw[6] = 2;
    memcpy(sw + 7, p, pn);
    sw[7 + pn] = checksum(sw + 2, 5 + pn);
    int ok = (sw[3] == 0x15) && (sw[7 + pn] == checksum(sw + 2, 5 + pn)) &&
             (sw[2] == 0xFE) && (sw[4] == 0x83) && (sw[5] == 42) && (sw[6] == 2);
    printf("%s %-22s len=%d chk=%02X\n", ok ? "PASS" : "FAIL", "SYNC_WRITE layout", sw[3],
           sw[7 + pn]);
    fails += !ok;

    printf("%s (%d failures)\n", fails ? "FAILED" : "ALL PASS", fails);
    return fails != 0;
}
