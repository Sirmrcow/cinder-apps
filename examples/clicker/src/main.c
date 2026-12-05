#include "bip.h"

static const BipApi *api;
static int width, height;
static int clicks, best;

/* Turns a number into text, since there is no sprintf. */
static void number_to_text(int value, char *out)
{
    char digits[12];
    int n = 0;
    do { digits[n++] = (char)('0' + value % 10); value /= 10; } while (value > 0);
    int i = 0;
    while (n > 0) { out[i++] = digits[--n]; }
    out[i] = '\0';
}

static int text_to_number(const char *text)
{
    int value = 0;
    while (*text >= '0' && *text <= '9') { value = value * 10 + (*text++ - '0'); }
    return value;
}

static void load_best(void)
{
    char text[16] = {0};
    if (api->storage_ready() && api->read_file("/CLICKER.TXT", text, sizeof(text) - 1, 0) > 0) {
        best = text_to_number(text);
    }
}

static void save_best(void)
{
    char text[16];
    number_to_text(best, text);
    int length = 0;
    while (text[length]) { ++length; }
    if (api->storage_ready()) { api->write_file("/CLICKER.TXT", text, (uint32_t)length); }
}

/* The button, in content-area coordinates. */
enum { BUTTON_X = 40, BUTTON_Y = 110, BUTTON_W = 180, BUTTON_H = 48 };

static void draw(void)
{
    char text[16];
    api->fill(0, 0, width, height, 0xf3f6ff);                        /* background */
    api->text(40, 24, 0x1c2340, BIP_FONT_UI, "Clicks");
    number_to_text(clicks, text);
    api->text(40, 50, 0x3e48a6, BIP_FONT_BODY, text);
    api->text(200, 24, 0x5e6787, BIP_FONT_SMALL, "Best");
    number_to_text(best, text);
    api->text(200, 44, 0x5e6787, BIP_FONT_UI, text);
    api->round_rect(BUTTON_X, BUTTON_Y, BUTTON_W, BUTTON_H, 12, 0x4654c8);
    api->text(BUTTON_X + (BUTTON_W - api->text_width(BIP_FONT_UI, "Click me")) / 2, BUTTON_Y + 13,
              0xffffff, BIP_FONT_UI, "Click me");
    api->text(40, 180, 0x5e6787, BIP_FONT_SMALL, "Space also counts. Close the window to quit.");
    api->present();                                                   /* show it */
}

static int on_button(int x, int y)
{
    return x >= BUTTON_X && x < BUTTON_X + BUTTON_W && y >= BUTTON_Y && y < BUTTON_Y + BUTTON_H;
}

int bip_main(const BipApi *cinder)
{
    api = cinder;
    if (api->version < 2) {             /* windows need API version 2 */
        return 1;
    }
    api->window_open("Clicker", 360, 220);
    api->window_size(&width, &height);
    load_best();
    draw();

    BipEvent event;
    while (api->wait_event(&event)) {   /* returns 0 when the window is closed */
        int counted = (event.type == BIP_EVENT_KEY && event.key == ' ') ||
                      ((event.type == BIP_EVENT_CLICK || event.type == BIP_EVENT_DOUBLE_CLICK) &&
                       on_button(event.x, event.y));
        if (counted) {
            ++clicks;
            if (clicks > best) { best = clicks; }
            draw();
        }
    }
    save_best();
    return 0;
}

