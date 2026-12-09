/* Provisional STM32F103C8 target for a measured I2C/SWD breakpoint demo. */
#include <stdint.h>

#ifndef DEMO_PEER
#define DEMO_PEER 0
#endif
#ifndef DEMO_EARLY_COMPLETE
#define DEMO_EARLY_COMPLETE 0
#endif

#define REG32(address) (*(volatile uint32_t *)(address))
#define RCC_CR       REG32(0x40021000u)
#define RCC_CFGR     REG32(0x40021004u)
#define RCC_APB2ENR  REG32(0x40021018u)
#define RCC_APB1ENR  REG32(0x4002101cu)
#define RCC_APB1RSTR REG32(0x40021010u)
#define AFIO_MAPR    REG32(0x40010004u)
#define GPIOA_CRL    REG32(0x40010800u)
#define GPIOA_IDR    REG32(0x40010808u)
#define GPIOA_BSRR   REG32(0x40010810u)
#define GPIOB_CRL    REG32(0x40010c00u)
#define I2C_CR1      REG32(0x40005400u)
#define I2C_CR2      REG32(0x40005404u)
#define I2C_OAR1     REG32(0x40005408u)
#define I2C_DR       REG32(0x40005410u)
#define I2C_SR1      REG32(0x40005414u)
#define I2C_SR2      REG32(0x40005418u)
#define I2C_CCR      REG32(0x4000541cu)
#define I2C_TRISE    REG32(0x40005420u)

#define PE          (1u << 0)
#define START       (1u << 8)
#define STOP        (1u << 9)
#define ACK         (1u << 10)
#define SB          (1u << 0)
#define ADDR        (1u << 1)
#define BTF         (1u << 2)
#define STOPF       (1u << 4)
#define RXNE        (1u << 6)
#define TXE         (1u << 7)
#define BUSY        (1u << 1)
#define ERROR_FLAGS ((1u << 8) | (1u << 9) | (1u << 10) | (1u << 11))

#define ADDRESS     0x42u
#define PAYLOAD     0xa5u
#define POLL_BUDGET 5000000u

/* Fixed address and field layout are asserted by the linker/check_image.py. */
struct witness {
    uint32_t phase;
    uint32_t started;
    uint32_t completed;
    uint32_t payload;
    uint32_t last_sr1;
    uint32_t last_sr2;
};
_Static_assert(sizeof(struct witness) == 24, "unexpected witness layout");
__attribute__((section(".witness"), used))
volatile struct witness demo_witness;

static void barrier(void)
{
    __asm volatile("dsb" ::: "memory");
}

__attribute__((noreturn))
static void fail(uint32_t reason)
{
    /* Capture registers only after failure; SR1/SR2 reads can clear ADDR. */
    demo_witness.last_sr1 = I2C_SR1;
    demo_witness.last_sr2 = I2C_SR2;
    demo_witness.phase = 0x80000000u | reason;
    GPIOA_BSRR = 1u << 17;  /* PA1 stays low after a failed transaction. */
    I2C_CR1 = 0;            /* Release this peripheral, never claim recovery. */
    barrier();
    for (;;) {
        __asm volatile("nop");
    }
}

static void configure(void)
{
    /* Use HSI directly: nominal CPU/APB1/APB2 clock is 8 MHz. */
    RCC_CR |= 1u;
    while ((RCC_CR & (1u << 1)) == 0) {}
    RCC_CFGR = 0;
    while ((RCC_CFGR & (3u << 2)) != 0) {}
    RCC_CR &= ~((1u << 24) | (1u << 16) | (1u << 19));
    RCC_APB2ENR |= (1u << 0) | (1u << 2) | (1u << 3);
    RCC_APB1ENR |= 1u << 21;
    (void)RCC_APB1ENR;
    AFIO_MAPR = 0;  /* Default I2C pins, JTAG and SWD remain enabled. */

    GPIOA_BSRR = (1u << 16) | (1u << 17);
    GPIOA_CRL = (GPIOA_CRL & ~0xffu) | 0x28u;
    /* PA0 is input with pull-down, PA1 is a 2 MHz push-pull marker. */
    GPIOB_CRL = (GPIOB_CRL & 0x00ffffffu) | 0xee000000u;
    /* PB6/PB7 are alternate-function open-drain. External pull-ups required. */
    RCC_APB1RSTR |= 1u << 21;
    RCC_APB1RSTR &= ~(1u << 21);
    I2C_CR1 = 0;
    I2C_CR2 = 8;
    I2C_CCR = 40;  /* Standard mode, nominal 100 kHz. */
    I2C_TRISE = 9;
    I2C_OAR1 = (1u << 14) | (ADDRESS << 1);
    I2C_CR1 = PE | (DEMO_PEER ? ACK : 0);
    demo_witness.payload = PAYLOAD;
    demo_witness.phase = 1;
    barrier();
}

#if !DEMO_PEER
static void wait_flag(uint32_t wanted, uint32_t timeout_reason)
{
    uint32_t budget = POLL_BUDGET;
    for (;;) {
        uint32_t status = I2C_SR1;
        if ((status & ERROR_FLAGS) != 0) {
            fail(0x10000u | (status & ERROR_FLAGS));
        }
        if ((status & wanted) != 0) {
            demo_witness.last_sr1 = status;
            return;
        }
        if (--budget == 0) {
            fail(timeout_reason);
        }
    }
}

static void wait_idle(uint32_t timeout_reason)
{
    uint32_t budget = POLL_BUDGET;
    while ((I2C_SR2 & BUSY) != 0) {
        if (--budget == 0) {
            fail(timeout_reason);
        }
    }
}

static void controller(void)
{
    for (;;) {
        /* A high signal at reset does not count as a fresh trigger. */
        while ((GPIOA_IDR & 1u) != 0) {}
        while ((GPIOA_IDR & 1u) == 0) {}
        GPIOA_BSRR = 1u << 17;
        demo_witness.started++;
        demo_witness.phase = 2;
        barrier();

        wait_idle(1);
        I2C_CR1 |= START;
        wait_flag(SB, 2);
        I2C_DR = ADDRESS << 1;
        wait_flag(ADDR, 3);
        /* SR1 was read by wait_flag; this SR2 read completes ADDR clearing. */
        demo_witness.last_sr2 = I2C_SR2;
        I2C_DR = PAYLOAD;
#if DEMO_EARLY_COMPLETE
        /* Deliberate demo defect: TXE means buffer empty, not ACK received. */
        wait_flag(TXE, 9);
        demo_witness.completed++;
        demo_witness.phase = 3;
        barrier();
        GPIOA_BSRR = 1u << 1;
#endif
        wait_flag(BTF, 4);  /* Cannot finish until the data ACK clock occurs. */
        I2C_CR1 |= STOP;
        wait_idle(5);
        uint32_t budget = POLL_BUDGET;
        while ((I2C_CR1 & STOP) != 0) {
            if (--budget == 0) {
                fail(6);
            }
        }
#if !DEMO_EARLY_COMPLETE
        demo_witness.completed++;
        demo_witness.phase = 3;
        barrier();
        GPIOA_BSRR = 1u << 1;
#endif
        /* PA1 and phase 3 remain visible until the next accepted trigger. */
    }
}
#else
static void peer(void)
{
    uint32_t received = 0;
    for (;;) {
        uint32_t status = I2C_SR1;
        if ((status & ERROR_FLAGS) != 0) {
            fail(0x10000u | (status & ERROR_FLAGS));
        }
        if ((status & ADDR) != 0) {
            demo_witness.last_sr2 = I2C_SR2;
            if ((demo_witness.last_sr2 & (1u << 2)) != 0) {
                fail(7);  /* This peer supports controller writes only. */
            }
            GPIOA_BSRR = 1u << 17;
            demo_witness.started++;
            demo_witness.phase = 2;
            received = 0;
        }
        if ((status & RXNE) != 0) {
            demo_witness.payload = I2C_DR & 0xffu;
            received++;
        }
        if ((status & STOPF) != 0) {
            /* Clear STOPF by the SR1 read above followed by a CR1 write. */
            I2C_CR1 = PE | ACK;
            if (received != 1 || demo_witness.payload != PAYLOAD) {
                fail(8);
            }
            demo_witness.last_sr1 = status;
            demo_witness.completed++;
            demo_witness.phase = 3;
            barrier();
            GPIOA_BSRR = 1u << 1;
        }
    }
}
#endif

int main(void)
{
    configure();
#if DEMO_PEER
    peer();
#else
    controller();
#endif
    return 0;
}
