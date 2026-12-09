"""Execute unchanged, pinned Zephyr STM32v1 interrupt handlers with host stubs.

This is a source-level register experiment, not a Cortex-M, Zephyr, or complete
STM32 peripheral emulator. Genuine driver decisions and ST low-level register
operations are compiled as C. Four LL wrappers supply explicitly listed MMIO
side effects. A separate caller controls interrupt delivery and future events.
"""

import ctypes
import hashlib
import json
from pathlib import Path
import re
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "zephyr-i2c-sources"
REVISIONS = {
    "before": "ce71fb46affb707b8fce9ac01723b92ae7724d35",
    "error_fix": "9f5bde79fc54890392a9d5c00b6ed650c6eb3c15",
    "completion_fix": "83f8c21a23b06445dd1dfacbc3cd5be8c95ba3b8",
    "after": "30b22fc8885dc1e3b29785a1c9739f4e9c605ad1",
}
HAL_REVISION = "39130f29ae37c1db34095478ca02b6419b70dcdc"
DRIVER_PATH = "drivers/i2c/i2c_stm32_v1.c"
DRIVER_HASHES = {
    "before": "b6668c17e81f1773f482c32b78b4f3b9fb05ec28ca2fde3785ff4cbecee2c8bb",
    "error_fix": "ca07c7ac157465e382d74e69b8e4cd8ef9aa8227eaf662ff980e060e951030c1",
    "completion_fix": "12bfc715209848a4659523b50b71bdf9d78d31b0d0cbbb53bd1b82c4e8da68a4",
    "after": "fea7cc00e807db79dae740d595afeb5177091494cb6b71a9415a1b3058a68837",
}
SOURCES = {
    label: ("zephyrproject-rtos/zephyr", revision, DRIVER_PATH,
            DRIVER_HASHES[label], label + ".c")
    for label, revision in REVISIONS.items()
}
SOURCES.update({
    "ll": ("zephyrproject-rtos/hal_stm32", HAL_REVISION,
           "stm32cube/stm32f4xx/drivers/include/stm32f4xx_ll_i2c.h",
           "d675d5e20effac4790a2664eed686ed1caa9af86e5f542bda7f6c05927d00d1d",
           "f4_ll_i2c.h"),
    "cmsis": ("zephyrproject-rtos/hal_stm32", HAL_REVISION,
              "stm32cube/stm32f4xx/soc/stm32f405xx.h",
              "10c3b2dfc2b358d62a55668a7085ef07c44fc01abca8f2a08c2640a538040c7b",
              "f4_cmsis.h"),
    "i2c": ("zephyrproject-rtos/zephyr", REVISIONS["after"],
            "include/zephyr/drivers/i2c.h",
            "3e24cbece00150208a1f2bac5fa2ead937db78baaf8471828a2b25901540d932",
            "i2c.h"),
    "driver_header": ("zephyrproject-rtos/zephyr", REVISIONS["after"],
                      "drivers/i2c/i2c_stm32.h",
                      "9fd8dae693b3ecbdd2efb8ef3c9eb8fc9cd6123391e51c477bbeefc16034ae97",
                      "driver.h"),
    "hal_license": ("zephyrproject-rtos/hal_stm32", HAL_REVISION,
                    "stm32cube/stm32f4xx/drivers/LICENSE.md",
                    "56f87432a0d96c233fec5a5782221e2a8b67d81d907e4ec0bea67e459e8bb70b",
                    "hal_license.md"),
    "cmsis_license": ("zephyrproject-rtos/hal_stm32", HAL_REVISION,
                      "stm32cube/stm32f4xx/soc/LICENSE.md",
                      "b40930bbcf80744c86c46a12bc9da056641d722716c378f5659b9e555ef833e1",
                      "cmsis_license.md"),
    "manifest": ("zephyrproject-rtos/zephyr", REVISIONS["after"], "west.yml",
                 "82fec91fd9c4a41a84b480d1ebb22645f2cefc0f258c0d187e813eb9f9b95b35",
                 "west.yml"),
})
DRIVER_FUNCTIONS = [
    "i2c_stm32_generate_start_condition",
    "i2c_stm32_disable_transfer_interrupts",
    "i2c_stm32_enable_transfer_interrupts",
    "i2c_stm32_controller_finish", "msg_init", "msg_end",
    "i2c_stm32_controller_mode_end",
    "handle_sb", "handle_addr", "handle_txe", "handle_rxne", "handle_btf",
    "i2c_stm32_event", "i2c_stm32_error",
]
LL_FUNCTIONS = [
    "LL_I2C_Enable", "LL_I2C_Disable", "LL_I2C_EnableIT_RX",
    "LL_I2C_GenerateStartCondition", "LL_I2C_GenerateStopCondition",
    "LL_I2C_DisableIT_TX", "LL_I2C_DisableIT_RX", "LL_I2C_DisableIT_EVT",
    "LL_I2C_DisableIT_BUF", "LL_I2C_DisableIT_ERR", "LL_I2C_EnableIT_ERR",
    "LL_I2C_EnableIT_EVT", "LL_I2C_EnableIT_BUF", "LL_I2C_TransmitData8",
    "LL_I2C_ReceiveData8", "LL_I2C_EnableBitPOS", "LL_I2C_DisableBitPOS",
    "LL_I2C_AcknowledgeNextData", "LL_I2C_ClearFlag_ADDR",
    "LL_I2C_ClearFlag_AF", "LL_I2C_ClearFlag_ARLO", "LL_I2C_ClearFlag_BERR",
    "LL_I2C_ClearFlag_OVR", "LL_I2C_IsActiveFlag_SB",
    "LL_I2C_IsActiveFlag_ADD10", "LL_I2C_IsActiveFlag_ADDR",
    "LL_I2C_IsActiveFlag_BTF", "LL_I2C_IsActiveFlag_TXE",
    "LL_I2C_IsActiveFlag_RXNE", "LL_I2C_IsActiveFlag_AF",
    "LL_I2C_IsActiveFlag_ARLO", "LL_I2C_IsActiveFlag_BERR",
    "LL_I2C_IsActiveFlag_OVR",
]

STUBS = r"""
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <errno.h>
#define CONFIG_I2C_STM32_INTERRUPT 1
#define IS_ENABLED(option) 0 /* Only invocation tests STM32F1, excluded here. */
#define __STATIC_INLINE static inline
#define __IO volatile
#define __fallthrough __attribute__((fallthrough))
#define BIT(n) (1U << (n))
#define LOG_DBG(...) adapter_log(__VA_ARGS__)
static void adapter_log(const char *format, ...) { (void)format; }
#define ARG_UNUSED(arg) ((void)(arg))
#define READ_BIT(reg, bits) ((reg) & (bits))
#define SET_BIT(reg, bits) ((reg) |= (bits))
#define CLEAR_BIT(reg, bits) ((reg) &= ~(bits))
#define MODIFY_REG(reg, clear, set) ((reg) = (((reg) & ~(clear)) | (set)))
/* Only fields touched by the extracted functions. Not a hardware ABI. */
typedef struct { volatile uint32_t CR1, CR2, SR1, SR2, DR; } I2C_TypeDef;
struct k_sem { uint32_t gives, pending, resets; };
struct i2c_msg { uint8_t *buf; uint32_t len; uint8_t flags; };
struct i2c_stm32_config { I2C_TypeDef *i2c; };
struct i2c_stm32_data {
    struct k_sem device_sync_sem;
    uint32_t dev_config;
    uint16_t target_address;
    struct {
        unsigned int is_restart, flags, is_write, is_arlo, is_nack, is_err;
        struct i2c_msg *msg;
        unsigned int len;
        uint8_t *buf;
    } current;
    bool smbalert_active;
};
struct device { const void *config; void *data; };
static void k_sem_give(struct k_sem *sem) { sem->gives++; sem->pending++; }
static void k_sem_reset(struct k_sem *sem) { sem->pending = 0; sem->resets++; }
static uint16_t stm32_reg_read(volatile uint32_t *reg) { return *reg; }
static void stm32_reg_write(volatile uint32_t *reg, uint16_t val) { *reg = val; }
static I2C_TypeDef registers;
static struct i2c_stm32_config config = { &registers };
static struct i2c_stm32_data data;
static struct device device = { &config, &data };
static struct i2c_msg message;
static uint8_t buffer[256], tx[4096], rx[4096];
static unsigned int tx_count, rx_count, addr_clear_calls;
static bool tx_shift_empty, rx_shift_valid;
static uint8_t rx_shift_byte;
static unsigned int unsupported_pipeline_reads;
"""

# Hardware effects are deliberately separate from all driver decision code.
# Macro renaming leaves the authentic LL bodies byte-for-byte unchanged.
MMIO_WRAPPERS = r"""
static void LL_I2C_Disable(I2C_TypeDef *i2c)
{
    source_LL_I2C_Disable(i2c);
    /* RM0090: PE=0 clears supported transfer flags, START, ACK and POS.
     * BUSY still reflects external lines while disabled. No STOP is invented. */
    i2c->CR1 &= ~(I2C_CR1_START | I2C_CR1_ACK | I2C_CR1_POS);
    i2c->SR1 &= ~(I2C_SR1_SB | I2C_SR1_ADDR | I2C_SR1_BTF | I2C_SR1_ADD10 |
                  I2C_SR1_STOPF | I2C_SR1_RXNE | I2C_SR1_TXE | I2C_SR1_BERR |
                  I2C_SR1_ARLO | I2C_SR1_AF | I2C_SR1_OVR);
    i2c->SR2 &= ~(I2C_SR2_MSL | I2C_SR2_TRA);
    tx_shift_empty = rx_shift_valid = false;
}
static void LL_I2C_ClearFlag_ADDR(I2C_TypeDef *i2c)
{
    source_LL_I2C_ClearFlag_ADDR(i2c);
    i2c->SR1 &= ~I2C_SR1_ADDR;
    addr_clear_calls++;
}
static void LL_I2C_TransmitData8(I2C_TypeDef *i2c, uint8_t val)
{
    uint32_t before = i2c->SR1;
    source_LL_I2C_TransmitData8(i2c, val);
    i2c->SR1 &= ~(I2C_SR1_TXE | I2C_SR1_BTF | I2C_SR1_SB | I2C_SR1_ADD10);
    /* First data / BTF writes immediately move into the empty shift register.
     * Address writes do not assert TXE during the address phase. */
    if (!(before & (I2C_SR1_SB | I2C_SR1_ADD10)) &&
        (tx_shift_empty || (before & I2C_SR1_BTF))) i2c->SR1 |= I2C_SR1_TXE;
    tx_shift_empty = false;
    if (tx_count < sizeof(tx)) tx[tx_count] = val;
    tx_count++;
}
static uint8_t LL_I2C_ReceiveData8(I2C_TypeDef *i2c)
{
    uint32_t before = i2c->SR1;
    uint8_t val = source_LL_I2C_ReceiveData8(i2c);
    i2c->SR1 &= ~(I2C_SR1_RXNE | I2C_SR1_BTF);
    if (rx_shift_valid) {
        i2c->DR = rx_shift_byte;
        i2c->SR1 |= I2C_SR1_RXNE;
        rx_shift_valid = false;
    } else if ((before & I2C_SR1_BTF) && !data.current.is_write) {
        unsupported_pipeline_reads++;
    }
    if (rx_count < sizeof(rx)) rx[rx_count] = val;
    rx_count++;
    return val;
}
"""
ACCESSORS = r"""
void adapter_reset(unsigned int is_write, unsigned int len, unsigned int flags,
                   unsigned int address, unsigned int original_len)
{
    memset(&registers, 0, sizeof(registers));
    memset(&data, 0, sizeof(data));
    memset(&message, 0, sizeof(message));
    memset(buffer, 0, sizeof(buffer));
    memset(tx, 0, sizeof(tx)); memset(rx, 0, sizeof(rx));
    tx_count = rx_count = addr_clear_calls = unsupported_pipeline_reads = 0;
    tx_shift_empty = rx_shift_valid = false; rx_shift_byte = 0;
    registers.CR1 = I2C_CR1_PE;
    data.target_address = address;
    data.current.is_write = !!is_write;
    data.current.len = len;
    data.current.flags = flags;
    data.current.buf = buffer;
    data.current.msg = &message;
    message.buf = buffer; message.len = original_len; message.flags = flags;
}
void adapter_begin_message(unsigned int is_write, unsigned int len,
                           unsigned int flags, unsigned int address,
                           unsigned int has_next, unsigned int next_flags)
{
    uint8_t next = next_flags;
    message.buf = buffer; message.len = len; message.flags = flags;
    msg_init(&device, &message, has_next ? &next : NULL, address,
             is_write ? I2C_REQUEST_WRITE : I2C_REQUEST_READ);
    i2c_stm32_enable_transfer_interrupts(&device);
    if (!is_write) LL_I2C_EnableIT_RX(&registers);
}
int adapter_finish_message(unsigned int has_next, unsigned int next_flags)
{
    uint8_t next = next_flags;
    return msg_end(&device, has_next ? &next : NULL, __func__);
}
void adapter_register(unsigned int index, unsigned int val)
{
    switch (index) {
    case 0: registers.CR1 = val; break;
    case 1: registers.CR2 = val; break;
    case 2: registers.SR1 = val; break;
    case 3: registers.SR2 = val; break;
    case 4: registers.DR = val; break;
    }
}
void adapter_buffer(unsigned int index, unsigned int val) { buffer[index] = val; }
void adapter_pipeline(unsigned int empty, unsigned int valid, unsigned int val)
{
    tx_shift_empty = !!empty; rx_shift_valid = !!valid; rx_shift_byte = val;
}
void adapter_event(void) { i2c_stm32_event(&device); }
int adapter_error(void) { return i2c_stm32_error(&device); }
void adapter_enable_interrupts(void) { i2c_stm32_enable_transfer_interrupts(&device); }
void adapter_disable_interrupts(void) { i2c_stm32_disable_transfer_interrupts(&device); }
unsigned int adapter_get(unsigned int index)
{
    switch (index) {
    case 0: return registers.CR1;
    case 1: return registers.CR2;
    case 2: return registers.SR1;
    case 3: return registers.SR2;
    case 4: return registers.DR;
    case 5: return data.current.len;
    case 6: return data.current.is_write;
    case 7: return data.current.is_nack;
    case 8: return data.current.is_arlo;
    case 9: return data.current.is_err;
    case 10: return data.current.is_restart;
    case 11: return data.device_sync_sem.gives;
    case 12: return data.current.buf - buffer;
    case 13: return tx_count;
    case 14: return rx_count;
    case 15: return addr_clear_calls;
    case 16: return message.len;
    case 17: return data.current.flags;
    case 18: return unsupported_pipeline_reads;
    case 19: return data.device_sync_sem.pending;
    case 20: return data.device_sync_sem.resets;
    }
    return 0;
}
unsigned int adapter_byte(unsigned int kind, unsigned int index)
{
    if (kind == 0) return buffer[index];
    return kind == 1 ? tx[index] : rx[index];
}
"""


def _fetch(label, info):
    repo, revision, source_path, expected_hash, filename = info
    url = f"https://raw.githubusercontent.com/{repo}/{revision}/{source_path}"
    path = BUILD / filename
    if not path.exists():
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = response.read()
        if hashlib.sha256(payload).hexdigest() != expected_hash:
            raise RuntimeError("Downloaded source hash mismatch: " + label)
        path.write_bytes(payload)
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected_hash:
        raise RuntimeError("Cached source hash mismatch: " + label)
    return payload.decode(), {"repository": repo, "commit": revision,
                              "source_path": source_path, "url": url,
                              "sha256": expected_hash, "bytes": len(payload)}


def _function(source, name):
    matches = re.findall(
        r"^(?:(?:static(?: inline)?|__STATIC_INLINE) )?(?:void|int|u?int\d+_t) "
        + re.escape(name) + r"\([^;]*?\)\n\{.*?^\}", source, re.M | re.S)
    if len(matches) != 1:
        raise RuntimeError(f"Expected one function {name}, found {len(matches)}")
    return matches[0]


def _definitions(source, required_code):
    """Extract exact single-line bit definitions and their dependencies."""
    definitions = dict(re.findall(r"^(#define\s+(\w+)\s+[^\n]+)$", source, re.M))
    definitions = {name: line for line, name in definitions.items()}
    selected = {}

    def visit(name):
        if name in selected or name not in definitions:
            return
        line = definitions[name]
        selected[name] = line
        for dependency in re.findall(r"\b(?:I2C_[A-Za-z0-9_]+|LL_I2C_[A-Z_]+|HEADER)\b", line):
            if dependency != name:
                visit(dependency)

    for name in re.findall(r"\b(?:I2C_[A-Za-z0-9_]+|LL_I2C_[A-Z_]+|HEADER)\b", required_code):
        visit(name)
    return "\n".join(selected.values())


class Driver:
    """One independent source revision; reset before every scenario."""

    def __init__(self, library):
        self.dll = ctypes.CDLL(str(library))
        signatures = {
            "adapter_reset": (None, [ctypes.c_uint] * 5),
            "adapter_begin_message": (None, [ctypes.c_uint] * 6),
            "adapter_finish_message": (ctypes.c_int, [ctypes.c_uint] * 2),
            "adapter_register": (None, [ctypes.c_uint] * 2),
            "adapter_buffer": (None, [ctypes.c_uint] * 2),
            "adapter_pipeline": (None, [ctypes.c_uint] * 3),
            "adapter_event": (None, []),
            "adapter_error": (ctypes.c_int, []),
            "adapter_enable_interrupts": (None, []),
            "adapter_disable_interrupts": (None, []),
            "adapter_get": (ctypes.c_uint, [ctypes.c_uint]),
            "adapter_byte": (ctypes.c_uint, [ctypes.c_uint] * 2),
        }
        for name, (result, arguments) in signatures.items():
            function = getattr(self.dll, name)
            function.restype, function.argtypes = result, arguments
        self.reset()

    def reset(self, is_write=True, length=0, flags=0, address=0x50,
              original_length=None, payload=b""):
        original_length = length if original_length is None else original_length
        if not 0 <= length <= original_length <= 256 or len(payload) > 256:
            raise ValueError("Expected 0 <= length <= original_length <= 256")
        if not 0 <= flags <= 255 or not 0 <= address < 128:
            raise ValueError("Only seven-bit addressing and byte flags are supported")
        self.dll.adapter_reset(is_write, length, flags, address, original_length)
        self.buffer_size = max(original_length, len(payload))
        for index, value in enumerate(payload):
            self.dll.adapter_buffer(index, value)

    def begin_message(self, is_write=True, length=0, flags=0, address=0x50,
                      payload=b"", next_msg_flags=None):
        """Execute authentic initialization and interrupt enabling, without waiting.

        Current registers, pipeline state, and trace counters are preserved.
        Message storage is replaced; completion_pending resets through the real
        msg_init call. The caller supplies peripheral progress and IRQ service.
        """
        if not 0 <= length <= 256 or len(payload) > 256:
            raise ValueError("Message and payload must fit 256 bytes")
        if not 0 <= flags <= 255 or not 0 <= address < 128:
            raise ValueError("Only seven-bit addressing and byte flags are supported")
        if next_msg_flags is not None and not 0 <= next_msg_flags <= 255:
            raise ValueError("Next message flags must fit uint8")
        self.buffer_size = max(length, len(payload))
        for index in range(256):
            self.dll.adapter_buffer(index, payload[index] if index < len(payload) else 0)
        self.dll.adapter_begin_message(is_write, length, flags, address,
                                       next_msg_flags is not None,
                                       0 if next_msg_flags is None else next_msg_flags)

    def finish_message(self, next_msg_flags=None):
        """Run authentic msg_end; the caller decides when its wait has completed.

        This does not execute k_sem_take, timeout/reset handling, or a scheduler.
        completion_pending records gives since the latest reset, not a modeled
        Zephyr thread consuming a semaphore.
        """
        if next_msg_flags is not None and not 0 <= next_msg_flags <= 255:
            raise ValueError("Next message flags must fit uint8")
        return self.dll.adapter_finish_message(next_msg_flags is not None,
                                               0 if next_msg_flags is None else next_msg_flags)

    def set_registers(self, *, cr1=None, cr2=None, sr1=None, sr2=None, dr=None):
        for index, value in enumerate((cr1, cr2, sr1, sr2, dr)):
            if value is not None:
                if not 0 <= value <= 0xFFFFFFFF:
                    raise ValueError("Raw register must fit uint32")
                self.dll.adapter_register(index, value)

    def set_pipeline(self, *, tx_shift_empty=False, rx_shift_byte=None):
        if rx_shift_byte is not None and not 0 <= rx_shift_byte <= 255:
            raise ValueError("Receive shift byte must fit uint8")
        self.dll.adapter_pipeline(tx_shift_empty, rx_shift_byte is not None,
                                  0 if rx_shift_byte is None else rx_shift_byte)

    def event(self):
        self.dll.adapter_event()
        if self.dll.adapter_get(18):
            raise RuntimeError("BTF receive requires an explicit receive shift byte")

    def error(self):
        return self.dll.adapter_error()

    def enable_interrupts(self):
        self.dll.adapter_enable_interrupts()

    def disable_interrupts(self):
        self.dll.adapter_disable_interrupts()

    def snapshot(self):
        names = ["cr1", "cr2", "sr1", "sr2", "dr", "length", "is_write",
                 "is_nack", "is_arlo", "is_err", "is_restart", "completion_gives",
                 "buffer_offset", "tx_count", "rx_count", "addr_clear_calls",
                 "original_length", "flags", "unsupported_pipeline_reads",
                 "completion_pending", "semaphore_resets"]
        state = {name: self.dll.adapter_get(index) for index, name in enumerate(names)}
        if state["tx_count"] > 4096 or state["rx_count"] > 4096:
            raise RuntimeError("MMIO recording capacity exceeded")
        for kind, name, count in ((0, "buffer", self.buffer_size),
                                  (1, "transmitted_bytes", state.pop("tx_count")),
                                  (2, "received_reads", state.pop("rx_count"))):
            state[name] = [self.dll.adapter_byte(kind, index) for index in range(count)]
        return state


def build_accessors():
    """Return ({before/error_fix/completion_fix/after: Driver}, provenance)."""
    BUILD.mkdir(parents=True, exist_ok=True)
    sources, source_provenance = {}, {}
    for label, info in SOURCES.items():
        sources[label], source_provenance[label] = _fetch(label, info)
    if not re.search(r"name: hal_stm32\s+revision: " + HAL_REVISION,
                     sources["manifest"]):
        raise RuntimeError("HAL revision is not pinned by the Zephyr manifest")
    ll_functions = [_function(sources["ll"], name) for name in LL_FUNCTIONS]
    wrapped = ["LL_I2C_Disable", "LL_I2C_ClearFlag_ADDR",
               "LL_I2C_TransmitData8", "LL_I2C_ReceiveData8"]
    prefix = "\n".join(f"#define {name} source_{name}" for name in wrapped)
    suffix = "\n".join(f"#undef {name}" for name in wrapped)
    compiled, drivers = {}, {}
    for label in REVISIONS:
        functions = [_function(sources[label], name) for name in DRIVER_FUNCTIONS]
        body = (prefix + "\n" + "\n\n".join(ll_functions) + "\n" + suffix
                + "\n" + MMIO_WRAPPERS + "\n\n".join(functions) + ACCESSORS)
        constants = _definitions("\n".join(sources.values()), body)
        notices = "\n".join(re.match(r"/\*.*?\*/", sources[key], re.S).group()
                            for key in (label, "ll", "cmsis"))
        licenses = "\n".join("/*\n" + sources[key] + "\n*/"
                             for key in ("hal_license", "cmsis_license"))
        generated = notices + "\n" + licenses + STUBS + constants + "\n" + body
        c_path, library = BUILD / (label + "-adapter.c"), BUILD / (label + "-adapter.so")
        c_path.write_text(generated)
        command = ["cc", "-std=c99", "-Wall", "-Wextra", "-Werror", "-fPIC",
                   "-shared", str(c_path), "-o", str(library)]
        subprocess.run(command, check=True)
        drivers[label] = Driver(library)
        compiled[label] = {
            "generated_c_sha256": hashlib.sha256(generated.encode()).hexdigest(),
            "extracted_function_sha256": {
                name: hashlib.sha256(function.encode()).hexdigest()
                for name, function in zip(DRIVER_FUNCTIONS, functions)},
        }
    provenance = {
        "revisions": REVISIONS, "sources": source_provenance,
        "adapter_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "driver_functions": DRIVER_FUNCTIONS, "ll_functions": LL_FUNCTIONS,
        "compiled": compiled,
        "compiler": subprocess.check_output(["cc", "--version"], text=True).splitlines()[0],
        "configuration": {"controller": True, "interrupts": True, "stm32_family": "STM32F4",
                          "target": False, "smbalert": False, "dma": False, "rtio": False},
        "limits": [
            "Unchanged reachable IRQ, message-init and message-end functions execute natively, not as Cortex-M firmware or Zephyr threads.",
            "Minimal source-compatible types; semaphore instrumentation counts gives and resets but models no wait, count limit, scheduler, NVIC, or watchdog.",
            "reset/raw setup bypasses initialization; begin_message runs authentic msg_init and transfer-IRQ enabling, and finish_message runs authentic msg_end.",
            "Step API omits k_sem_take, timeout/error-reset path and higher transaction validation; caller decides when thread execution resumes.",
            "Authentic ST LL bodies operate on ordinary memory with four separately declared MMIO wrappers.",
            "PE disable clears modeled transfer flags, START/ACK/POS, MSL/TRA and pipeline state; BUSY and uncompleted STOP remain for the external peer.",
            "ADDR clear clears ADDR only; completed START/STOP effects belong to the caller.",
            "DR write clears SB/ADD10/BTF and clears TXE except immediate shift on BTF or explicitly supplied empty-shift state.",
            "DR read clears RXNE/BTF; an explicitly supplied receive shift byte advances to DR and reasserts RXNE.",
            "One explicit receive shift byte supported; BTF receive without it is rejected as an unsupported model state.",
            "No spontaneous START, STOP, address, data, or elapsed-time progression inside handlers.",
            "No guarantee initial flags are jointly reachable on silicon; register-level scenarios require separate justification.",
        ],
    }
    return drivers, provenance


if __name__ == "__main__":
    _, source_provenance = build_accessors()
    print(json.dumps(source_provenance, indent=2))
