#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_elf.h"
#include "session.h"

enum { WATCHER_APP_DISPLAY = 1, WATCHER_APP_TOUCH = 4 };

/* 一类可安装 App 的板级宿主。load、start、stop、tick 都在持锁时被调用;touch 由会话任务
 * 直接调用,不持锁,宿主用原子量交接。worker 为真时 tick 在独立任务里跑,不拖住会话循环。*/
typedef struct {
    uint8_t id;
    uint8_t resources;
    uint32_t period_us; /* 两次 tick 的最小间隔 */
    bool worker; /* 这种 tick 收不到 session,不能上行 */
    bool (*load)(esp_elf_t *elf, uint8_t *image, size_t size); /* 重定位并核对 ABI */
    bool (*start)(void); /* 可选:加载之后;返回 false 则卸载 */
    int (*tick)(const body_session_cfg_t *session); /* 0 正常;1 App 失效,卸载;-1 上行失败,结束会话 */
    void (*stop)(void); /* 可选:卸载之前 */
    void (*touch)(int x, int y, int phase); /* 可选:持有触摸期间的每个采样 */
} watcher_app_host_t;

bool watcher_app_init(void);
void watcher_app_disconnect(void);
/* 板载 App 是否持有这组资源中的任意一项。*/
bool watcher_app_owns(unsigned resources);
void watcher_app_touch(int x, int y, int phase);
/* 向当前 App 的入口发一次请求。入口的返回值加载器不转发,非 0 只表示请求没送达。*/
int watcher_app_request(int operation, char **args);
int watcher_app_command(const body_session_cfg_t *session, const body_frame_t *frame);
int watcher_app_pump(const body_session_cfg_t *session);
