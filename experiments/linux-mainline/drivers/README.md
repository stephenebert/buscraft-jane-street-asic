# Where did −121 °C come from?

The LM63 sent no temperature byte. My adapter returned −121 for the missing ACK. Linux put the result in a signed byte and multiplied by 1,000. The read of `temp1_input` succeeded and printed `-121000`.

These links go to the [Linux revision I ran](https://github.com/torvalds/linux/commit/c912c0c963de8cfd561de2f7711a06eb3a623f6c). The [SMBus byte and word helpers](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/i2c/i2c-core-smbus.c#L138-L187) pass errors back unchanged. So does the [word swap](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/include/linux/i2c.h#L162-L167).

| Driver | What happened with −121 |
|---|---|
| [LM63](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/lm63.c#L271-L290), [ADM1025](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/adm1025.c#L134-L137), [ADM1029](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/adm1029.c#L129-L133) | All three used the signed byte as a temperature. |
| [LM95241](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/lm95241.c#L86-L117) | The high byte read failed. The low byte came back zero. Together they gave −121 °C. |
| [DS1621](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/ds1621.c#L193-L232), [LM77](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/lm77.c#L77-L121) | Each converted the failed word read to a temperature. I got −0.438 °C and −7.5 °C respectively. Changing the error to −6 gave zero for both. |
| [AD7414](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/ad7414.c#L81-L110), [EMC2103](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/emc2103.c#L85-L98) | Both kept the old temperature and marked the cache valid. The EMC2103 [returned 20.5 °C again](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/emc2103.c#L146-L181). The clean run gave 26.5 °C. |

## What I changed

I tried [six local changes](controls.patch). All 24 failed reads gave me the chosen error. The other 240 paired readings agreed. DS1621 and LM77 stop the refresh on error and invalidate the cache. The other four continue reading the remaining registers and can cache the error. I left ADM1029 and EMC2103 alone.

I reused the [7.3.8 changes](../../../evidence/README.md#one-missing-ack) directly for DS1621, ADM1025 and LM95241. Two more needed just the surrounding lines updated. [LM77](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/lm77.c#L120) switched from `jiffies` to `get_jiffies_64()` for `last_updated`. [AD7414](https://github.com/torvalds/linux/blob/c912c0c963de8cfd561de2f7711a06eb3a623f6c/drivers/hwmon/ad7414.c#L41) changed `next_update` from `unsigned long` to `u64`.

LM63 took more work. I left the new CTF2301 branch alone. I kept the LM63 read result in an `int` and [checked it under the existing lock](controls.patch#L184-L207) before converting a good byte to `s8`.

## Check the diff offline

From this directory, give [the checker](check_sources.py) a clean Linux source tree at the revision above. Python 3.11 or later is enough.

```sh
python3 -B check_sources.py /path/to/linux
```

The [stock](stock-source.sha256) and [control](control-source.sha256) lists show the eight files above. The checker reconstructs the changes in memory, matches both complete build lists of 254 files under `drivers/hwmon/*.c` by SHA-256 and regenerates the diff byte for byte. It leaves your tree alone. This checks the source files. It doesn't boot Linux.

The diff retains the six drivers’ [GPL-2.0-or-later license](../../robust_trigger/LICENSE.GPL-2.0).
