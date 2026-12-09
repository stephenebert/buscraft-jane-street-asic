#ifndef EEPROM_PICO_CAPTURE_H
#define EEPROM_PICO_CAPTURE_H

#include <stdbool.h>
#include <stdint.h>
#include "hardware/pio.h"

#define CAP_SYS_HZ 120000000u
#define CAP_SAMPLE_HZ 20000000u
#define CAP_WORDS 20000u
#define CAP_SAMPLES_PER_WORD 16u
#define CAPTURE_US 16000u
#define CAP_TRIGGER_TIMEOUT_US 30000000u
/* Polling/drain allowance, not additional samples or a measured MCU bound. */
#define CAP_DRAIN_ALLOWANCE_US 1000u

enum {
    CAP_LOSS_RXSTALL = 1u << 0,
    CAP_LOSS_DMA = 1u << 1,
    CAP_LOSS_PROGRESS = 1u << 2,
    CAP_LOSS_CLOCK = 1u << 3
};

/* One owner/core; do not reconfigure its PIO, DMA, pins or clock while armed. */
typedef struct {
    volatile uint32_t *words;
    uint32_t capacity_words;
    PIO pio;
    uint sm, offset, trigger_gpio;
    int dma;
    uint32_t available, loss;
    bool initialized, armed, complete;
} cap_t;

/* Buffer must be aligned, static SRAM and remain alive; this driver owns bus
 * pins as SIO inputs with pulls off. It DOES NOT alter trigger pin direction
 * or function: host GP21 may remain its SIO output. Require trigger low at arm.
 * PIO0, one claimed SM/relative IRQ, and one claimed DMA channel are reserved.
 */
bool cap_init(cap_t *cap, volatile uint32_t *buffer, uint32_t word_count,
              uint bus_base, uint trigger_gpio);
bool cap_arm(cap_t *cap);
uint32_t cap_available_words(cap_t *cap);
uint32_t cap_loss(cap_t *cap);
bool cap_done(cap_t *cap);
/* Freeze a safe prefix. An intentional early stop is not itself sample loss;
 * cap_done remains false and any partial ISR/FIFO tail is excluded. */
void cap_stop(cap_t *cap);
/* Caller must bound index by a prior cap_available_words() * 16 snapshot.
 * Sample bit0=bus_base (SDA), bit1=bus_base+1 (SCL), earliest pair at word LSB.
 */
uint8_t cap_read_sample(const cap_t *cap, uint32_t index);

#endif
