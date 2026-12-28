#include "watcher_message_abi.h"

int main(int operation, char **args)
{
    if (operation == WATCHER_DESCRIBE) {
        *(uint32_t *)args[0] = WATCHER_MESSAGE_ABI;
        return 0;
    }
    if (operation != WATCHER_MESSAGE)
        return 1;
    watcher_message_t *message = (watcher_message_t *)args[0];
    const char text[] = "Watcher ELF heartbeat";
    for (unsigned i = 0; i < sizeof text; ++i)
        message->text[i] = text[i];
    return 0;
}
