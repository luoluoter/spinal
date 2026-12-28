#ifndef BODY_CAMERA_PREVIEW_WIRE_H
#define BODY_CAMERA_PREVIEW_WIRE_H

/* A client writes the 32-byte pre-shared token, then reads independent
 * JPEGs, each prefixed by a network-order uint32 length. */
#define BODY_PREVIEW_TOKEN_SIZE 32
#define BODY_PREVIEW_MAX_JPEG (128 * 1024)
#define BODY_PREVIEW_PORT 8091
#define BODY_PREVIEW_IDLE_MS 5000
#define BODY_PREVIEW_KEEPALIVE 0u
#define BODY_PREVIEW_FIXED_LENS 0x40000000u
#define BODY_PREVIEW_WATCHER_SIZE 416
#define BODY_PREVIEW_LIGHT_MARKER "\xff\xfe\x00\x06" "BLT2"
#define BODY_PREVIEW_LIGHT_MARKER_V1 "\xff\xfe\x00\x06" "BLT1"
#define BODY_PREVIEW_LIGHT_MARKER_SIZE 8
#define BODY_PREVIEW_LIGHT_STATE 0x10000000u
#define BODY_PREVIEW_LIGHT_UNAVAILABLE 0xff
#define BODY_PREVIEW_SET_LIGHT 0x65
#define BODY_PREVIEW_QUERY_LIGHT 0x66
#define BODY_PREVIEW_CAPTURE_MS 14000
#define BODY_PREVIEW_FPS_NORMAL 10
#define BODY_PREVIEW_FPS_LOW 5
#define BODY_PREVIEW_RATE_NORMAL 0x60
#define BODY_PREVIEW_RATE_LOW 0x61
#define BODY_PREVIEW_STANDBY 0x62
#define BODY_PREVIEW_SOURCE_WIDTH 320
#define BODY_PREVIEW_SOURCE_HEIGHT 240
#define BODY_PREVIEW_VGA_WIDTH 640
#define BODY_PREVIEW_VGA_HEIGHT 480
#define BODY_PREVIEW_RES_QVGA 0x63
#define BODY_PREVIEW_RES_VGA 0x64

/* An authenticated preview client may send one shutter byte. The next
 * still reply uses the high bit of its length; a zero still length is a
 * capture failure. Ordinary preview frames keep their original encoding. */
#define BODY_PREVIEW_SHUTTER 0x53
#define BODY_PREVIEW_SHUTTER_FINE 0x54
#define BODY_PREVIEW_SHUTTER_VGA 0x55
#define BODY_PREVIEW_SHUTTER_VGA_FINE 0x56
#define BODY_PREVIEW_STILL_FLAG 0x80000000u
#define BODY_PREVIEW_MAX_STILL (768 * 1024)

#define BODY_CAMERA_PAIR_SSID_LEN 12
/* Quarter-dBm units. The lens and display normally sit a few centimetres apart. */
#define BODY_CAMERA_DIRECT_TX_POWER 48
#define BODY_CAMERA_LENS_IP "192.168.4.250"

#endif
