#ifndef MCP23017_MEASUREMENT_CAPTURE_H
#define MCP23017_MEASUREMENT_CAPTURE_H
#include <stdbool.h>
#include <stdint.h>
#include "hardware/pio.h"

#define MEASUREMENT_SYS_HZ 120000000u
#define MEASUREMENT_RECORDER_WORDS 40000u
#define MEASUREMENT_PROBE_WORDS 1000u
typedef enum { MEASUREMENT_RECORDER8, MEASUREMENT_HOST_PROBE } measurement_profile;
enum { MEASUREMENT_RXSTALL=1u, MEASUREMENT_DMA_ERROR=2u,
       MEASUREMENT_PROGRESS_ERROR=4u, MEASUREMENT_CLOCK_ERROR=8u };
typedef struct {
    volatile uint32_t *words;
    uint32_t word_count, sample_count, sample_hz, bits, base_gpio, trigger_gpio, divider;
    uint32_t available, loss;
    PIO pio;
    uint sm, offset;
    int dma;
    measurement_profile profile;
    bool initialized, armed, complete;
} measurement_capture;

/* One owner/core. Caller keeps aligned static SRAM buffer alive. Bus/sample
 * pins become inputs without pulls; a separate trigger GPIO keeps its function
 * and direction (the recorder's trigger is itself within the input group).
 * This supports only the two fixed profiles above. No GPIO output PIO code. */
bool measurement_init(measurement_capture *, volatile uint32_t *, measurement_profile);
bool measurement_arm(measurement_capture *);
uint32_t measurement_available(measurement_capture *);
uint32_t measurement_loss(measurement_capture *);
bool measurement_done(measurement_capture *);
void measurement_stop(measurement_capture *);
uint8_t measurement_sample(const measurement_capture *, uint32_t index);
/* No USB/formatting inside wait. Bounds: 30 s before trigger/first word,
 * capture duration + 1 ms afterwards. PIO halts at the exact sample count. */
const char *measurement_wait(measurement_capture *);
void measurement_banner(const measurement_capture *);
void measurement_export(measurement_capture *, const char *status);
#endif
