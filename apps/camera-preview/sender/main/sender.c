#include "camera_app_abi.h"

int main(int operation, char **args) {
    if (operation == CAMERA_APP_DESCRIBE)
        *(uint32_t *)args[0] = CAMERA_APP_ABI;
    if (operation == CAMERA_APP_FRAME) {
        camera_app_frame_t *frame = (camera_app_frame_t *)args[0];
#ifdef CAMERA_ECONOMY
        frame->deliver_usb = frame->sequence % 3 == 0;
#else
        if (frame->publish) {
            frame->publish(frame->jpeg, frame->length);
            frame->deliver_usb = 0;
        } else {
            frame->deliver_usb = frame->sequence % 2 == 0;
        }
#endif
    }
    return 0;
}
