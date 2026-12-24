/*
 * stc-argb - control the STC ARGB MCU (I2C addr 0x43 on _SB.PC02.I2C2)
 * on Lecoo/LecooH810 (MaxSun "商科 H810M") desktop.
 *
 * Frame format (reverse-engineered from MaxSun AacHal_x64.dll):
 *   [0x00, 0x53, 0x02, zone1_count, zone2_count, then (zone1+zone2) x G,R,B]
 *   zone counts are read from the MCU info block (offset 0x26, 0x27).
 *
 * usage:
 *   stc-argb off [--wait N]                 turn all LEDs off (black frame)
 *   stc-argb on [RRGGBB] [--wait N]         fill all LEDs with a colour (default ffffff)
 *   stc-argb set RRGGBB [RRGGBB ...] [--wait N]  per-LED colours (rest black)
 *   stc-argb status                         print MCU info block
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <fcntl.h>
#include <unistd.h>
#include <limits.h>
#include <sys/ioctl.h>
#include <linux/i2c.h>
#include <linux/i2c-dev.h>
#include <errno.h>

#define ADDR 0x43
#define PCI_HINT "0000:80:15.2"
#define MAX_LEDS 255

static int find_bus(void)
{
    for (int n = 0; n < 64; n++) {
        char link[PATH_MAX], real[PATH_MAX];
        snprintf(link, sizeof(link), "/sys/class/i2c-dev/i2c-%d/device", n);
        ssize_t len = readlink(link, real, sizeof(real) - 1);
        if (len <= 0) continue;
        real[len] = 0;
        if (strstr(real, PCI_HINT)) return n;
    }
    return 2;
}

static int open_bus(int wait_s)
{
    char dev[64];
    snprintf(dev, sizeof(dev), "/dev/i2c-%d", find_bus());
    for (int t = 0; t < wait_s * 5; t++) {
        int fd = open(dev, O_RDWR);
        if (fd >= 0) return fd;
        usleep(200000);
    }
    fprintf(stderr, "stc-argb: cannot open %s: %s\n", dev, strerror(errno));
    return -1;
}

static int read_info(int fd, unsigned char *info, int len)
{
    unsigned char ptr = 0x00;
    struct i2c_msg msgs[2] = {
        { .addr = ADDR, .flags = 0, .len = 1, .buf = &ptr },
        { .addr = ADDR, .flags = I2C_M_RD, .len = len, .buf = info },
    };
    struct i2c_rdwr_ioctl_data d = { .msgs = msgs, .nmsgs = 2 };
    return ioctl(fd, I2C_RDWR, &d) == 2 ? 0 : -1;
}

static int get_counts(int fd, unsigned char *n1, unsigned char *n2)
{
    unsigned char info[0x40];
    memset(info, 0, sizeof(info));
    *n1 = 0x40; *n2 = 0x40;
    if (read_info(fd, info, sizeof(info)) == 0 &&
        info[0] == 0x49 && info[1] == 0x53 && info[2] == 0x4b &&
        info[13] == 0x41 && info[14] == 0x50) {
        if (info[0x26] || info[0x27]) { *n1 = info[0x26]; *n2 = info[0x27]; }
        fprintf(stderr, "stc-argb: STC MCU fw %.4s, zones %u+%u\n", (char *)info + 9, *n1, *n2);
        return 1;
    }
    fprintf(stderr, "stc-argb: warning: MCU signature not found, using %u+%u\n", *n1, *n2);
    return 0;
}

static int parse_color(const char *s, unsigned int *out)
{
    if (*s == '#') s++;
    size_t l = strlen(s);
    if (l != 6 || strspn(s, "0123456789abcdefABCDEF") != 6) return -1;
    *out = (unsigned int)strtoul(s, NULL, 16);
    return 0;
}

int main(int argc, char **argv)
{
    int wait_s = 5;
    const char *cmd = NULL;
    const char *args[512];
    int nargs = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--wait") && i + 1 < argc) { wait_s = atoi(argv[++i]); }
        else if (!cmd) cmd = argv[i];
        else if (nargs < 512) args[nargs++] = argv[i];
    }

    /* if invoked as stc-argb-off, default to off */
    if (!cmd) {
        const char *base = strrchr(argv[0], '/');
        base = base ? base + 1 : argv[0];
        cmd = strstr(base, "off") ? "off" : NULL;
    }
    if (!cmd) {
        fprintf(stderr, "usage: %s off | on [RRGGBB] | set RRGGBB... | status\n", argv[0]);
        return 2;
    }

    int fd = open_bus(wait_s);
    if (fd < 0) return 1;

    if (!strcmp(cmd, "status")) {
        unsigned char info[0x40];
        memset(info, 0, sizeof(info));
        if (read_info(fd, info, sizeof(info)) != 0) {
            fprintf(stderr, "read failed: %s\n", strerror(errno));
            close(fd);
            return 1;
        }
        unsigned char n1, n2;
        get_counts(fd, &n1, &n2);
        for (int i = 0; i < 0x30; i++) printf("%02x ", info[i]);
        printf("\n[%.4s]\n", (char *)info + 9);
        close(fd);
        return 0;
    }

    unsigned char n1, n2;
    get_counts(fd, &n1, &n2);
    int total_leds = n1 + n2;
    unsigned int colors[MAX_LEDS];
    for (int i = 0; i < MAX_LEDS; i++) colors[i] = 0;

    if (!strcmp(cmd, "off")) {
        /* already black */
    } else if (!strcmp(cmd, "on")) {
        unsigned int c = 0xffffff;
        if (nargs >= 1 && parse_color(args[0], &c) != 0) {
            fprintf(stderr, "stc-argb: bad colour '%s' (need RRGGBB)\n", args[0]);
            close(fd); return 2;
        }
        for (int i = 0; i < total_leds && i < MAX_LEDS; i++) colors[i] = c;
    } else if (!strcmp(cmd, "set")) {
        if (nargs < 1) { fprintf(stderr, "stc-argb: set needs at least one RRGGBB\n"); close(fd); return 2; }
        for (int i = 0; i < nargs && i < total_leds && i < MAX_LEDS; i++) {
            unsigned int c;
            if (parse_color(args[i], &c) != 0) {
                fprintf(stderr, "stc-argb: bad colour '%s'\n", args[i]);
                close(fd); return 2;
            }
            colors[i] = c;
        }
    } else {
        fprintf(stderr, "stc-argb: unknown command '%s'\n", cmd);
        close(fd); return 2;
    }

    int len = 5 + total_leds * 3;
    unsigned char *buf = calloc(1, len);
    if (!buf) { close(fd); return 1; }
    buf[0] = 0x00; buf[1] = 0x53; buf[2] = 0x02; buf[3] = n1; buf[4] = n2;
    for (int i = 0; i < total_leds; i++) {
        unsigned int c = colors[i];
        buf[5 + i * 3 + 0] = (c >> 8) & 0xff;   /* G */
        buf[5 + i * 3 + 1] = (c >> 16) & 0xff;  /* R */
        buf[5 + i * 3 + 2] = c & 0xff;          /* B */
    }
    struct i2c_msg msg = { .addr = ADDR, .flags = 0, .len = len, .buf = buf };
    struct i2c_rdwr_ioctl_data d = { .msgs = &msg, .nmsgs = 1 };
    int r = ioctl(fd, I2C_RDWR, &d);
    int err = errno;
    free(buf);
    close(fd);
    if (r != 1) {
        fprintf(stderr, "stc-argb: I2C write failed: %s\n", strerror(err));
        return 1;
    }
    return 0;
}