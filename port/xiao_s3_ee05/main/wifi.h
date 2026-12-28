#ifndef BODY_WIFI_H
#define BODY_WIFI_H

#include <stdbool.h>
#include <stdint.h>

/* 入网(配网层):mode="wifi"=STA 入外部网(凭据 Kconfig/NVS,留空不启 TCP);
 * mode="ap"=自持热点 BODY-<mac尾> 192.168.4.1(零凭据)。两者共用 :7788 会话服务。*/
void wifi_and_server_start(const char *mode);
void wifi_scan_dump(void); /* SCAN 串口命令:扫周围 AP,printf 列表到 console */
bool wifi_provision(const char *ssid, const char *pass);
bool wifi_has_creds(void);
bool wifi_sta_online(void);
bool wifi_clock_open(const char *nerve, bool *temporary);
void wifi_clock_close(bool temporary);
const char *wifi_ip_str(void);

/* Temporary phone setup applies credentials only after a station DHCP lease. */
void wifi_phone_start(bool hotspot);
bool wifi_phone_trial(const char *ssid, const char *password);
uint8_t wifi_phone_status(void);

#endif
