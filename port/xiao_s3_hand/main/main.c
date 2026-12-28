/* body @ xiao_s3_hand — soarm 机械手控制板(验收固件,L1/L2)
 *
 * 职责:上电 → 扫描 6 个舵机 → 读限位 → 循环上报关节位置/电压/温度。
 * 本版**不上力矩**:臂可自由手掰,用于明天验证"总线通 + 可读"(L1/L2)。
 * 控制命令(L3 小动)与 body 协议接入(神经)是下一步,见 port/xiao_s3_hand/README.md。
 *
 * 接线(XIAO ↔ 舵机驱动板 UART 排针,交叉):
 *   HAND_TX_GPIO → 板 RX   HAND_RX_GPIO ← 板 TX   GND ↔ GND
 * 舵机电源由驱动板 DC 口外部供给;XIAO 走自己的 USB。 */
#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "feetech.h"

/* 引脚待到货核对(见本工程 README):先用 lcd147 上确认空闲的一对。
 * GPIO8(D9)= SPI MISO,SD 卡不用时空闲;GPIO10(D16)= Plus 的电池 ADC 脚。
 * 两者在 lcd147 固件里:GPIO8 未用,GPIO16 才是电池 ADC —— 故 8/10 可用。 */
#define HAND_TX_GPIO 8
#define HAND_RX_GPIO 10
#define HAND_UART_NUM 1
#define HAND_BAUD 1000000

void app_main(void) {
    printf("BODY HAND boot (soarm / Feetech STS3215, %d baud)\n", HAND_BAUD);
    fflush(stdout);
    if (ft_begin(HAND_UART_NUM, HAND_TX_GPIO, HAND_RX_GPIO, HAND_BAUD) != 0) {
        printf("HAND: uart begin failed\n");
        fflush(stdout);
        return;
    }
    vTaskDelay(pdMS_TO_TICKS(300)); /* 等舵机上电稳定 */
    uint8_t mask = ft_scan();
    printf("HAND: ping mask=0x%02x  %d/6 servos\n", mask, __builtin_popcount(mask));
    fflush(stdout);
    if (mask == 0) {
        /* L1 门槛没过:不打死循环刷屏,给出排查方向后停 */
        printf("HAND: NO SERVO ANSWERED. Check: servo power / baud(try 921600) / "
               "TX-RX swap / common GND.\n");
        fflush(stdout);
        for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
    }
    ft_load_limits();
    ft_state_t st;
    int tick = 0;
    for (;;) {
        uint8_t m = ft_read_state(&st);
        if ((tick++ % 10) == 0) { /* 2Hz 打印,足够人读 */
            printf("HAND: m=0x%02x pos", m);
            for (int i = 0; i < FT_MAX_JOINTS; i++)
                printf(" %5d", (m & (1u << i)) ? st.position[i] : -1);
            printf(" | V");
            for (int i = 0; i < FT_MAX_JOINTS; i++)
                if (m & (1u << i)) printf(" %d.%d", st.voltage_dv[i] / 10, st.voltage_dv[i] % 10);
            printf(" | T");
            for (int i = 0; i < FT_MAX_JOINTS; i++)
                if (m & (1u << i)) printf(" %d", st.temperature_c[i]);
            printf(" | err %lu\n", (unsigned long)st.io_errors);
            fflush(stdout);
        }
        vTaskDelay(pdMS_TO_TICKS(200));
    }
}
