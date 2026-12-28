#ifndef EE05_MENU_H
#define EE05_MENU_H

#include <stdbool.h>
#include "fb.h"

enum { EE05_MENU_LEFT = 48, EE05_MENU_TOP = 111, EE05_MENU_WIDTH = 704,
       EE05_MENU_ROW_PITCH = 44, EE05_MENU_ROW_HEIGHT = 40, EE05_MENU_ROWS = 7 };

typedef struct {
    const char *title;
    const char *subtitle;
    const char *items[EE05_MENU_ROWS];
    const char *notice;
    const char *hint;
    unsigned count, selected;
    int startup;
    bool chinese;
    bool update_view;
    uint8_t update_percent;
} ee05_menu_view_t;

void ee05_menu_draw(body_fb_t *fb, const ee05_menu_view_t *view);

#endif
