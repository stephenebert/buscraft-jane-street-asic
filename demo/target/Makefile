CROSS ?= arm-none-eabi-
CC = $(CROSS)gcc
OBJCOPY = $(CROSS)objcopy
SIZE = $(CROSS)size
PYTHON ?= python3
BUILD ?= build
CFLAGS = -mcpu=cortex-m3 -mthumb -std=c11 -Os -g3 -Wall -Wextra -Werror \
         -ffreestanding -fno-builtin -ffunction-sections -fdata-sections \
         -fno-unwind-tables -fno-asynchronous-unwind-tables
LDFLAGS = -nostdlib -Wl,--gc-sections -T stm32f103c8.ld

.PHONY: all check clean
all: $(BUILD)/controller.bin $(BUILD)/faulty.bin $(BUILD)/peer.bin check

$(BUILD):
	mkdir -p $@

$(BUILD)/startup.o: startup.S | $(BUILD)
	$(CC) -mcpu=cortex-m3 -mthumb -g3 -c $< -o $@

$(BUILD)/controller.o: main.c | $(BUILD)
	$(CC) $(CFLAGS) -DDEMO_PEER=0 -c $< -o $@

$(BUILD)/peer.o: main.c | $(BUILD)
	$(CC) $(CFLAGS) -DDEMO_PEER=1 -c $< -o $@

$(BUILD)/faulty.o: main.c | $(BUILD)
	$(CC) $(CFLAGS) -DDEMO_PEER=0 -DDEMO_EARLY_COMPLETE=1 -c $< -o $@

$(BUILD)/%.elf: $(BUILD)/%.o $(BUILD)/startup.o stm32f103c8.ld
	$(CC) $(CFLAGS) $(LDFLAGS) -Wl,-Map,$(@:.elf=.map) $(filter %.o,$^) -o $@
	$(SIZE) $@

$(BUILD)/%.bin: $(BUILD)/%.elf
	$(OBJCOPY) -O binary $< $@

check: $(BUILD)/controller.elf $(BUILD)/faulty.elf $(BUILD)/peer.elf
	$(PYTHON) check_image.py $(BUILD)/controller.elf $(BUILD)/faulty.elf $(BUILD)/peer.elf

clean:
	rm -rf $(BUILD)
