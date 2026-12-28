/* feetech.h — Feetech STS/SMS 总线舵机协议层(IDF uart,无 Arduino 依赖)。
 *
 * 协议事实来自跑通过的 ESP32-S3 实现(Juxi-Technology/SO-ARM_NanoCam lib/scservo)
 * 与 Feetech 寄存器表;安全守则见 port/xiao_s3_hand/README.md。
 *
 * 总线:TTL 半双工,单线 DATA(经驱动板收发转换;XIAO 只出 TX/RX/GND 三线)。
 * 帧:FF FF ID LEN INST PARAM… CHK,CHK = ~(ID+LEN+INST+PARAM…) & 0xFF */
#ifndef BODY_FEETECH_H
#define BODY_FEETECH_H

#include <stdbool.h>
#include <stdint.h>

#define FT_MAX_JOINTS 6
#define FT_POS_MAX 4095      /* 0..4095 == 0..360deg */
#define FT_MODEL_STS3215 777 /* 寄存器 3~4 读出 */

/* ---- 指令 ---- */
enum { FT_PING = 0x01, FT_READ = 0x02, FT_WRITE = 0x03, FT_SYNC_WRITE = 0x83 };

/* ---- 寄存器 ---- */
enum {
    FT_REG_VERSION = 0, FT_REG_MODEL_L = 3, FT_REG_ID = 5, FT_REG_BAUD = 6,
    FT_REG_MIN_ANGLE_L = 9, FT_REG_MAX_ANGLE_L = 11, FT_REG_OFS_L = 31, FT_REG_MODE = 33,
    FT_REG_TORQUE_ENABLE = 40, FT_REG_ACC = 41, FT_REG_GOAL_POSITION_L = 42,
    FT_REG_GOAL_SPEED_L = 46, FT_REG_PRESENT_POSITION_L = 56, FT_REG_PRESENT_VOLTAGE = 62,
    FT_REG_PRESENT_TEMPERATURE = 63,
};

typedef struct {
    int16_t range_min, range_max; /* 软限位(raw);来自舵机 EEPROM,写目标前强制检查 */
    bool present;                 /* 最近一次 Ping 应答 */
} ft_joint_t;

typedef struct {
    int16_t position[FT_MAX_JOINTS];
    uint8_t voltage_dv[FT_MAX_JOINTS];   /* 0.1V */
    uint8_t temperature_c[FT_MAX_JOINTS];
    uint8_t present_mask;                /* bit n = 关节 n+1 应答 */
    uint32_t io_errors;
} ft_state_t;

/* 打开总线。tx_gpio/rx_gpio 经 GPIO 矩阵映射;baud 通常 1000000(舵机默认)。
 * 返回 0 成功。 */
int ft_begin(int uart_num, int tx_gpio, int rx_gpio, int baud);

/* 逐个 Ping。返回应答位掩码(bit n = ID n+1 应答);0 = 总线不通/无供电/波特率不对。 */
uint8_t ft_scan(void);

/* 读所有关节的限位到 soft limits(上电后调一次)。返回成功个数。 */
int ft_load_limits(void);

/* 读全部关节当前位置/电压/温度。返回 present_mask。 */
uint8_t ft_read_state(ft_state_t *out);

/* 单关节目标位置,带软限位 + 步长限幅(防跳变)。speed=0 不限速。
 * 返回 0 成功;-1 越限;-2 总线错。 */
int ft_set_joint(int joint /*1..6*/, int position, uint16_t speed, uint8_t acc);

/* 六关节同步写(一条 SYNC_WRITE,只写 2 字节 GOAL_POSITION —— 守则 2)。
 * positions 为 raw;越任一限位则整体拒绝(全 0 返回)。 */
int ft_set_all(const int position[FT_MAX_JOINTS]);

/* 力矩开关。上力矩前自动把目标写成当前位(守则 1)。 */
int ft_torque(bool enable);

/* 读单寄存器;失败返回 -1。 */
int ft_read_reg(uint8_t id, uint8_t reg, uint8_t *val);
int ft_read_reg16(uint8_t id, uint8_t reg, int *val);

#endif
