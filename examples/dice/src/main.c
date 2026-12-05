/* Dice: roll two dice with the button, Space or Enter. Keeps the last five totals. */
#include "bip.h"

static const BipApi *api;
static int width, height;
static int die_a = 1, die_b = 1, rolls;
static int history[5], history_count;
static uint32_t seed = 0x9e3779b9u;

enum { BUTTON_W = 160, BUTTON_H = 44 };

static uint32_t next_random(void)
{
    uint32_t value;
    if (api->version >= 6 && api->net_random(&value)) { return value; }
    seed ^= seed << 13;   /* fallback when the system has no random source */
    seed ^= seed >> 17;
    seed ^= seed << 5;
    return seed;
}

static void number_text(int value, char *out)
{
    char digits[12];
    int n = 0;
    do { digits[n++] = (char)('0' + value % 10); value /= 10; } while (value > 0);
    while (n > 0) { *out++ = digits[--n]; }
    *out = 0;
}

static void draw_die(int x, int y, int size, int value)
{
    api->round_rect(x, y, size, size, size / 6, 0xffffff);
    int pip = size / 7, c = size / 2, lo = size / 4, hi = size - size / 4;
    int spots[7][2] = {{c, c}, {lo, lo}, {hi, hi}, {hi, lo}, {lo, hi}, {lo, c}, {hi, c}};
    static const unsigned char layout[7] = {0, 0x01, 0x06, 0x07, 0x1e, 0x1f, 0x7e};
    for (int i = 0; i < 7; ++i) {
        if (layout[value] & (1u << i)) {
            api->round_rect(x + spots[i][0] - pip / 2, y + spots[i][1] - pip / 2, pip, pip, pip / 2, 0x1b2140);
        }
    }
}

static int button_x(void) { return (width - BUTTON_W) / 2; }
static int button_y(void) { return height - BUTTON_H - 52; }

static void draw(void)
{
    char text[64];
    api->window_size(&width, &height);
    api->fill(0, 0, width, height, 0x2f7a4f);
    int size = (height - 170) < (width - 60) / 2 ? height - 170 : (width - 60) / 2;
    if (size < 40) { size = 40; }
    int left = (width - size * 2 - 20) / 2;
    draw_die(left, 24, size, die_a);
    draw_die(left + size + 20, 24, size, die_b);

    if (rolls) {
        char *out = text;
        for (const char *p = "Total "; *p; ++p) { *out++ = *p; }
        number_text(die_a + die_b, out);
    } else {
        for (int i = 0; (text[i] = "Press Roll to start"[i]); ++i) {}
    }
    api->text((width - api->text_width(BIP_FONT_BODY, text)) / 2, 36 + size, 0xffffff, BIP_FONT_BODY, text);

    if (history_count > 1) {
        char *out = text;
        for (const char *p = "Before: "; *p; ++p) { *out++ = *p; }
        for (int i = 1; i < history_count; ++i) {
            number_text(history[i], out);
            while (*out) { ++out; }
            if (i + 1 < history_count) { *out++ = ','; *out++ = ' '; }
        }
        *out = 0;
        api->text((width - api->text_width(BIP_FONT_SMALL, text)) / 2, 68 + size, 0xcfe8d8, BIP_FONT_SMALL, text);
    }

    api->round_rect(button_x(), button_y(), BUTTON_W, BUTTON_H, 12, 0xffb347);
    api->text(button_x() + (BUTTON_W - api->text_width(BIP_FONT_UI, "Roll")) / 2, button_y() + 12,
              0x1b2140, BIP_FONT_UI, "Roll");
    const char *hint = "Space or Enter also rolls.";
    api->text((width - api->text_width(BIP_FONT_SMALL, hint)) / 2, height - 30, 0xcfe8d8, BIP_FONT_SMALL, hint);
    api->present();
}

static void roll(void)
{
    die_a = (int)(next_random() % 6) + 1;
    die_b = (int)(next_random() % 6) + 1;
    ++rolls;
    for (int i = 4; i > 0; --i) { history[i] = history[i - 1]; }
    history[0] = die_a + die_b;
    if (history_count < 5) { ++history_count; }
    draw();
}

int bip_main(const BipApi *cinder)
{
    api = cinder;
    if (api->version < 2) { return 1; }
    if (!api->window_open("Dice", 380, 300)) { return 1; }
    draw();
    BipEvent event;
    while (api->wait_event(&event)) {
        int on_button = (event.type == BIP_EVENT_CLICK || event.type == BIP_EVENT_DOUBLE_CLICK) &&
                        event.x >= button_x() && event.x < button_x() + BUTTON_W &&
                        event.y >= button_y() && event.y < button_y() + BUTTON_H;
        if (on_button || (event.type == BIP_EVENT_KEY && (event.key == ' ' || event.key == '\n'))) { roll(); }
        else if (event.type == BIP_EVENT_WINDOW) { draw(); }
    }
    return 0;
}
