.PHONY: test clean
CC ?= cc
CFLAGS ?= -O2 -g -std=c11 -Wall -Wextra -Werror -pedantic
BUILD := build-native

test: $(BUILD)/test_host
	./$(BUILD)/test_host

$(BUILD)/breakpoint_program.h: generate_program.py ../../tools/protocol_program.py
	python3 generate_program.py $@

$(BUILD)/test_host: protocol_host.c protocol_host.h test_host.c $(BUILD)/breakpoint_program.h
	$(CC) $(CFLAGS) -I$(BUILD) protocol_host.c test_host.c -o $@

clean:
	rm -rf $(BUILD)
