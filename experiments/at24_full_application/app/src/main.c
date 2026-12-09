/* SPDX-License-Identifier: Apache-2.0 */
#include <zephyr.h>
#include <device.h>
#include <drivers/eeprom.h>
#include <posix_board_if.h>

void at24_test_setup(void);
void at24_test_finish(int write_rc, int read_rc, uint8_t received);

void main(void)
{
    struct device *eeprom = device_get_binding("AT24_TEST");
    if (!eeprom) { printk("INVALID device\n"); posix_exit(2); }
    at24_test_setup();
    uint8_t written = 0xca, received = 0x35;
    int write_rc = eeprom_write(eeprom, 3, &written, 1);
    int read_rc = eeprom_read(eeprom, 3, &received, 1);
    at24_test_finish(write_rc, read_rc, received);
    posix_exit(0);
}
