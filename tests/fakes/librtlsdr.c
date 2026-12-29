/*
 * Fake librtlsdr. The real rtl_test, rtl_sdr, rtl_fm and pyrtlsdr can
 * load it in place of the real library. It behaves like one R820T
 * dongle (as in a V3) that receives noise, and a carrier on 100.1 MHz.
 *
 * Set FAKE_SDR_DIR to a folder. "usb" in it is the lock on the
 * device, "log" is what was done, and the dongle is gone while
 * "unplugged" exists.
 */
#include <fcntl.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

#define CARRIER 100100000.0
#define SDR void *dev
typedef void (*callback)(unsigned char *, uint32_t, void *);

static int usb = -1, direct;
static volatile int cancelled;
static uint32_t freq, rate = 2048000;
static double phase;

static const char *path(const char *name)
{
    static char p[4096];
    const char *folder = getenv("FAKE_SDR_DIR");
    snprintf(p, sizeof p, "%s/%s", folder ? folder : "/tmp", name);
    return p;
}

static void note(const char *format, ...)
{
    FILE *f = fopen(path("log"), "a");
    va_list args;
    if (!f)
        return;
    va_start(args, format);
    vfprintf(f, format, args);
    va_end(args);
    fclose(f);
}

uint32_t rtlsdr_get_device_count(void)
{
    return access(path("unplugged"), F_OK) != 0;
}

const char *rtlsdr_get_device_name(uint32_t i) { return "Fake RTL-SDR"; }

int rtlsdr_get_device_usb_strings(uint32_t i, char *maker, char *product,
                                  char *serial)
{
    if (i >= rtlsdr_get_device_count())
        return -2;
    if (maker) strcpy(maker, "Realtek");
    if (product) strcpy(product, "RTL2838UHIDIR");
    if (serial) strcpy(serial, "00000042");
    return 0;
}

int rtlsdr_get_index_by_serial(const char *serial)
{
    return strcmp(serial, "00000042") ? -3 : 0;
}

int rtlsdr_open(void **dev, uint32_t i)
{
    if (i >= rtlsdr_get_device_count())
        return -1;
    usb = open(path("usb"), O_CREAT | O_RDWR | O_CLOEXEC, 0666);
    if (flock(usb, LOCK_EX | LOCK_NB)) {
        note("lib BUSY\n");
        close(usb);
        return -6;
    }
    *dev = &usb;
    direct = 0;
    cancelled = 0;
    note("lib open\n");
    return 0;
}

int rtlsdr_close(SDR)
{
    note("lib close\n");
    close(usb);
    return 0;
}

int rtlsdr_get_tuner_type(SDR) { return 5; }

int rtlsdr_set_center_freq(SDR, uint32_t f)
{
    if (!direct && (f < 24000000 || f > 1766000000)) {
        note("lib rejected %u\n", f);
        return -1;
    }
    freq = f;
    note("lib freq %u\n", f);
    return 0;
}

uint32_t rtlsdr_get_center_freq(SDR) { return freq; }

int rtlsdr_set_direct_sampling(SDR, int on)
{
    direct = on;
    note("lib direct %d\n", on);
    return rtlsdr_set_center_freq(dev, freq);
}

int rtlsdr_get_direct_sampling(SDR) { return direct; }
int rtlsdr_set_sample_rate(SDR, uint32_t r) { rate = r; return 0; }
uint32_t rtlsdr_get_sample_rate(SDR) { return rate; }

int rtlsdr_get_tuner_gains(SDR, int *gains)
{
    static const int values[] = {0, 90, 207, 297, 402, 496};
    if (gains) memcpy(gains, values, sizeof values);
    return 6;
}

/* Arrives as fast as from a real dongle */
int rtlsdr_read_sync(SDR, void *buffer, int length, int *count)
{
    unsigned char *b = buffer;
    double step = 2 * M_PI * (CARRIER - freq) / rate;
    int heard = fabs(CARRIER - freq) < rate / 2.0;
    struct timespec wait = {
        length / 2 / rate, 1e9 * fmod(length / 2.0 / rate, 1)};
    nanosleep(&wait, NULL);
    for (int i = 0; i + 1 < length; i += 2) {
        b[i] = 120 + rand() % 16 + (heard ? 40 * cos(phase) : 0);
        b[i + 1] = 120 + rand() % 16 + (heard ? 40 * sin(phase) : 0);
        phase = fmod(phase + step, 2 * M_PI);
    }
    *count = length;
    return 0;
}

int rtlsdr_read_async(SDR, callback send, void *ctx, uint32_t buffers,
                      uint32_t length)
{
    int count;
    unsigned char *b;
    if (!length)
        length = 262144;
    b = malloc(length);
    while (!cancelled) {
        rtlsdr_read_sync(dev, b, length, &count);
        send(b, length, ctx);
    }
    free(b);
    return 0;
}

int rtlsdr_wait_async(SDR, callback send, void *ctx)
{
    return rtlsdr_read_async(dev, send, ctx, 0, 0);
}

int rtlsdr_cancel_async(SDR) { cancelled = 1; return 0; }

/* Settings that make no difference here */
#define IGNORED(name) int rtlsdr_##name(SDR, ...) { return 0; }
IGNORED(reset_buffer)
IGNORED(set_agc_mode)
IGNORED(set_bias_tee)
IGNORED(set_bias_tee_gpio)
IGNORED(set_freq_correction)
IGNORED(get_freq_correction)
IGNORED(set_offset_tuning)
IGNORED(get_offset_tuning)
IGNORED(set_testmode)
IGNORED(set_tuner_bandwidth)
IGNORED(set_tuner_gain)
IGNORED(get_tuner_gain)
IGNORED(set_tuner_gain_mode)
IGNORED(set_tuner_if_gain)
IGNORED(set_dithering)
IGNORED(set_xtal_freq)
IGNORED(get_xtal_freq)
IGNORED(get_usb_strings)
IGNORED(write_eeprom)
IGNORED(read_eeprom)
