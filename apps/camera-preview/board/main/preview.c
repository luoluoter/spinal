#include "preview_abi.h"
#include "sdkconfig.h"

int main(int operation, char **args) {
    if (operation == PREVIEW_DESCRIBE) {
        *(uint32_t *)args[0] = PREVIEW_ABI;
        return 0;
    }
    const preview_io_t *io = (const preview_io_t *)args[0];
    if (operation == PREVIEW_START)
        return io->configure(CONFIG_BODY_PREVIEW_HOST, CONFIG_BODY_PREVIEW_TOKEN) ? 0 : -1;
    if (operation == PREVIEW_TICK)
        io->present();
    return 0;
}
