/* feetech.c — 见 feetech.h。
 * 实现要点:
 *  - 半双工:发完一帧立刻等应答,超时 4ms(守则 5:缺舵机不能饿死主循环)
 *  - 帧尾校验和 = ~(ID + LEN + INST + PARAMS…) & 0xFF
 *  - 所有写操作先过软限位(守则 4);ft_torque(true) 先把目标写成当前位(守则 1)
 *  - 同步写只写 2 字节 GOAL_POSITION(守则 2:不碰速度/加速度寄存器) */
#include "feetech.h"

#include <driver/uart.h>
#include <esp_log.h>
#include <string.h>

static const char *TAG = "feetech";

#define FT_TIMEOUT_MS 4
#define FT_MAX_STEP 200 /* 单次目标相对当前位的最大步长(raw),防跳变 */

static uart_port_t s_uart = UART_NUM_MAX;
static ft_joint_t s_j[FT_MAX_JOINTS];
static uint32_t s_err;
static int s_pos[FT_MAX_JOINTS]; /* 最近一次读到的位置,作步长限幅的基准 */
static bool s_have_pos;

static void flush_rx(void) { uart_flush_input(s_uart); }

static void bus_tx(const uint8_t *buf, int n) {
    uart_write_bytes(s_uart, buf, n);
    uart_wait_tx_done(s_uart, pdMS_TO_TICKS(20));
}

static uint8_t checksum(const uint8_t *from_id, int n) {
    uint8_t sum = 0;
    for (int i = 0; i < n; i++) sum += from_id[i];
    return (uint8_t)(~sum);
}

/* 读一帧完整应答 FF FF ID LEN ERR [PARAMS…] CHK。
 * 成功:返回 PARAMS 长度(>=0),params 填入 out(不含 ERR);err 填错误位。失败:-1。 */
static int bus_frame(uint8_t *out, int cap, uint8_t *err) {
    uint8_t b;
    int guarded = 0;
    for (;;) { /* 同步头 FF FF */
        if (uart_read_bytes(s_uart, &b, 1, pdMS_TO_TICKS(FT_TIMEOUT_MS)) != 1) return -1;
        if (b != 0xFF) {
            if (++guarded > 128) return -1;
            continue;
        }
        if (uart_read_bytes(s_uart, &b, 1, pdMS_TO_TICKS(2)) != 1) return -1;
        if (b == 0xFF) break;
    }
    uint8_t hdr[2]; /* ID LEN */
    if (uart_read_bytes(s_uart, hdr, 2, pdMS_TO_TICKS(4)) != 2) return -1;
    uint8_t id = hdr[0], len = hdr[1];
    if (len < 2 || len > 62) return -1;
    uint8_t body[64]; /* ERR + params + CHK,共 len-1 字节 */
    int body_n = len - 1;
    if (uart_read_bytes(s_uart, body, body_n, pdMS_TO_TICKS(8)) != body_n) return -1;
    uint8_t sum = id + len;
    for (int i = 0; i < body_n - 1; i++) sum += body[i];
    if ((uint8_t)(~sum) != body[body_n - 1]) {
        s_err++;
        ESP_LOGW(TAG, "bad checksum id=%u", id);
        return -1;
    }
    if (err) *err = body[0];
    int pn = body_n - 2;
    if (pn < 0) pn = 0;
    if (pn > cap) pn = cap;
    if (pn) memcpy(out, body + 1, pn);
    return pn;
}

/* 发一帧并等应答。无应答/坏帧/舵机报错 = -1。 */
static int transaction(uint8_t id, uint8_t inst, const uint8_t *params, int pn,
                       uint8_t *out, int cap) {
    /* 帧布局对齐 Feetech 参考 SCS.cpp::writeBuf:
     *   无参数(PING):          FF FF ID 02 INST CHK              LEN = 2
     *   带参数(READ/WRITE):    FF FF ID LEN INST P… CHK          LEN = 2 + pn
     *   (参考:msgLen=2; 有数据时 msgLen += nLen+1,而 nLen 含 MemAddr → 2+pn) */
    uint8_t tx[80];
    int len = 2 + pn;
    tx[0] = 0xFF; tx[1] = 0xFF; tx[2] = id; tx[3] = (uint8_t)len; tx[4] = inst;
    int frame_n = 5;
    if (pn) {
        memcpy(tx + 5, params, pn);
        frame_n = 5 + pn;
    }
    tx[frame_n] = checksum(tx + 2, frame_n - 2);
    flush_rx();
    bus_tx(tx, frame_n + 1);
    uint8_t err = 0;
    uint8_t buf[40];
    if (!out) { out = buf; cap = sizeof buf; }
    int n = bus_frame(out, cap, &err);
    if (n < 0) {
        s_err++;
        return -1;
    }
    if (err) { /* 舵机报错:指令不可用/过载/过温/范围错等 */
        s_err++;
        ESP_LOGW(TAG, "servo %u error=0x%02x", id, err);
        return -1;
    }
    return n;
}

int ft_begin(int uart_num, int tx_gpio, int rx_gpio, int baud) {
    s_uart = (uart_port_t)uart_num;
    uart_config_t cfg = {
        .baud_rate = baud, .data_bits = UART_DATA_8_BITS, .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1, .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    esp_err_t e = uart_driver_install(s_uart, 512, 0, 0, NULL, 0);
    if (e == ESP_ERR_INVALID_STATE) {
        uart_driver_delete(s_uart);
        e = uart_driver_install(s_uart, 512, 0, 0, NULL, 0);
    }
    if (e != ESP_OK) return -1;
    ESP_ERROR_CHECK(uart_param_config(s_uart, &cfg));
    ESP_ERROR_CHECK(uart_set_pin(s_uart, tx_gpio, rx_gpio, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));
    memset(s_j, 0, sizeof s_j);
    ESP_LOGI(TAG, "bus uart%d tx=%d rx=%d @%d", uart_num, tx_gpio, rx_gpio, baud);
    return 0;
}

uint8_t ft_scan(void) {
    uint8_t mask = 0;
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        uint8_t out[4];
        s_j[i].present = transaction(i + 1, FT_PING, NULL, 0, out, sizeof out) >= 0;
        if (s_j[i].present) mask |= (uint8_t)(1u << i);
    }
    ESP_LOGI(TAG, "ping mask=0x%02x (%d/6)", mask, __builtin_popcount(mask));
    return mask;
}

int ft_load_limits(void) {
    int ok = 0;
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        if (!s_j[i].present) continue;
        uint8_t out[4];
        /* 最小角(9~10)与最大角(11~12)不相邻,分两次读 */
        if (transaction(i + 1, FT_READ, (uint8_t[]){FT_REG_MIN_ANGLE_L, 2}, 2, out, 2) != 2) continue;
        s_j[i].range_min = (int16_t)(out[0] | (out[1] << 8));
        if (transaction(i + 1, FT_READ, (uint8_t[]){FT_REG_MAX_ANGLE_L, 2}, 2, out, 2) != 2) continue;
        s_j[i].range_max = (int16_t)(out[0] | (out[1] << 8));
        if (s_j[i].range_min >= s_j[i].range_max) { /* EEPROM 里的值不可信:放开到全量程 */
            s_j[i].range_min = 0;
            s_j[i].range_max = FT_POS_MAX;
        }
        ok++;
        ESP_LOGI(TAG, "servo %d range [%d, %d]", i + 1, s_j[i].range_min, s_j[i].range_max);
    }
    return ok;
}

int ft_read_reg(uint8_t id, uint8_t reg, uint8_t *val) {
    int v;
    if (ft_read_reg16(id, reg, &v) < 0) return -1; /* 注意:这条读 2 字节,单字节寄存器用 transaction */
    *val = (uint8_t)v;
    return 0;
}

int ft_read_reg16(uint8_t id, uint8_t reg, int *val) {
    uint8_t out[2];
    if (transaction(id, FT_READ, (uint8_t[]){reg, 2}, 2, out, 2) != 2) return -1;
    *val = out[0] | (out[1] << 8);
    return 0;
}

static int read_byte_reg(uint8_t id, uint8_t reg) {
    uint8_t out[2];
    if (transaction(id, FT_READ, (uint8_t[]){reg, 1}, 2, out, 1) != 1) return -1;
    return out[0];
}

uint8_t ft_read_state(ft_state_t *st) {
    memset(st, 0, sizeof *st);
    uint8_t mask = 0;
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        if (!s_j[i].present) continue;
        int pos, volt, temp;
        /* 位置 56~57,电压 62,温度 63:不连续,分三次读(每次 ~1ms,6 关节 ~18ms) */
        if (ft_read_reg16(i + 1, FT_REG_PRESENT_POSITION_L, &pos) < 0) continue;
        if ((volt = read_byte_reg(i + 1, FT_REG_PRESENT_VOLTAGE)) < 0) continue;
        if ((temp = read_byte_reg(i + 1, FT_REG_PRESENT_TEMPERATURE)) < 0) continue;
        st->position[i] = (int16_t)pos;
        st->voltage_dv[i] = (uint8_t)volt;
        st->temperature_c[i] = (uint8_t)temp;
        s_pos[i] = pos;
        mask |= (uint8_t)(1u << i);
    }
    s_have_pos = mask != 0;
    st->present_mask = mask;
    st->io_errors = s_err;
    return mask;
}

/* 软限位 + 步长检查。返回 0 允许,-1 拒绝。 */
static int guard(int i, int position) {
    const ft_joint_t *j = &s_j[i];
    if (position < j->range_min || position > j->range_max) {
        ESP_LOGW(TAG, "joint %d target %d out of [%d,%d] - rejected", i + 1, position,
                 j->range_min, j->range_max);
        return -1;
    }
    if (s_have_pos) {
        int step = position > s_pos[i] ? position - s_pos[i] : s_pos[i] - position;
        if (step > FT_MAX_STEP) {
            ESP_LOGW(TAG, "joint %d step %d > %d - rejected", i + 1, step, FT_MAX_STEP);
            return -1;
        }
    }
    return 0;
}

int ft_set_joint(int joint, int position, uint16_t speed, uint8_t acc) {
    if (joint < 1 || joint > FT_MAX_JOINTS) return -1;
    int i = joint - 1;
    if (!s_j[i].present) return -2;
    if (guard(i, position)) return -1;
    uint8_t p[2] = {(uint8_t)position, (uint8_t)(position >> 8)};
    /* 只写 GOAL_POSITION(守则 2);speed/acc 为 0 时不写对应寄存器 */
    int n = 0;
    uint8_t q[6] = {FT_REG_GOAL_POSITION_L, p[0], p[1]};
    n = 3;
    if (speed) { q[n++] = 0; q[n++] = 0; } /* 预留:speed 写入需单独事务(地址 46 不与 42 相邻) */
    (void)acc;
    uint8_t out[4];
    return transaction(joint, FT_WRITE, q, n, out, sizeof out) < 0 ? -2 : 0;
}

int ft_set_all(const int position[FT_MAX_JOINTS]) {
    uint8_t p[FT_MAX_JOINTS * 3];
    int n = 0;
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        if (!s_j[i].present) return -2;
        if (guard(i, position[i])) return -1;
    }
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        p[n++] = (uint8_t)(i + 1);
        p[n++] = (uint8_t)position[i];
        p[n++] = (uint8_t)(position[i] >> 8);
    }
    /* SYNC_WRITE:广播 0xFE 无应答。起始地址 42,每舵机 2 字节 */
    uint8_t tx[48];
    int len = 3 + n; /* INST + addr + datalen + n + CHK */
    tx[0] = 0xFF; tx[1] = 0xFF; tx[2] = 0xFE; tx[3] = (uint8_t)len; tx[4] = FT_SYNC_WRITE;
    tx[5] = FT_REG_GOAL_POSITION_L; tx[6] = 2;
    memcpy(tx + 7, p, n);
    tx[7 + n] = checksum(tx + 2, 5 + n);
    flush_rx();
    bus_tx(tx, 8 + n);
    return 0;
}

int ft_torque(bool enable) {
    if (enable) {
        /* 守则 1:上力矩前,把目标写成当前位,防止旧目标导致跳变 */
        ft_state_t st;
        if (ft_read_state(&st) == 0) return -2;
        int cur[FT_MAX_JOINTS];
        for (int i = 0; i < FT_MAX_JOINTS; i++) cur[i] = s_pos[i];
        if (ft_set_all(cur) != 0) return -2;
        /* 守则 3:ACC=254、GOAL_SPEED=0(对齐 LeRobot configure_motors) */
        for (int i = 0; i < FT_MAX_JOINTS; i++) {
            if (!s_j[i].present) continue;
            uint8_t out[4];
            transaction(i + 1, FT_WRITE, (uint8_t[]){FT_REG_ACC, 254}, 2, out, sizeof out);
            transaction(i + 1, FT_WRITE, (uint8_t[]){FT_REG_GOAL_SPEED_L, 0, 0}, 3, out, sizeof out);
        }
    }
    for (int i = 0; i < FT_MAX_JOINTS; i++) {
        if (!s_j[i].present) continue;
        uint8_t out[4];
        if (transaction(i + 1, FT_WRITE, (uint8_t[]){FT_REG_TORQUE_ENABLE, enable ? 1 : 0}, 2,
                        out, sizeof out) < 0)
            return -2;
    }
    ESP_LOGI(TAG, "torque %s", enable ? "ON" : "OFF");
    return 0;
}
