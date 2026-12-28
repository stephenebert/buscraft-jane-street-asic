# How did two warm thermometers give me zero?

In the [first experiment](../shared-wire/) I stopped as soon as Linux found the two thermometers. This time I wanted a temperature.

I put the same two IDs into [two DS18B20 programs](firmware.py). I set A to 21 °C and B to 34 °C. I let Linux find A, connected B to the same simulated wire, then read A's temperature without letting Linux search again.

| Linux | How the driver asked for the reading | What I got from `w1_slave` |
|---|---|---|
| 5.6.0 | Skip ROM, so both replied | `crc=0d YES` and `t=0` |
| 7.3.8 | Match ROM with A's ID, so B stayed quiet | `crc=2d YES` and `t=21000` |

The temperature is in thousandths of a degree Celsius. I used the stock drivers in QEMU. Linux [fixed the DS18B20 selection problem in 2020](https://github.com/torvalds/linux/commit/c8ad65f6fbfdcb9b620674ef456020eef2bfeb36). I wanted to see how far I could get with two good replies.

## Where did the checksum come from?

Engine 0 could pull UIO0 low or let go. Engine 1 could do the same on UIO4. I [joined the pins outside the simulated chip](bench.sv). A zero from either engine won. Here are the bytes I recovered from each pin and from the wire.

```text
                  temperature                    CRC
A, 21 °C             50 01     23 05 7f ff 0c 10  2d
B, 34 °C             20 02     23 05 7f ff 0c 10  df
Both together        00 00     23 05 7f ff 0c 10  0d
One at 0 °C          00 00     23 05 7f ff 0c 10  0d
```

I picked 21 and 34 because I knew the last byte would work too. In hex, `2d AND df` is `0d`, exactly the checksum for the eight bytes on the wire. Neither engine sent a reading of zero by itself.

I raised B by one count to 34.0625 °C. The temperature bytes were still zero. Now the last byte was `0c`. Linux 5.6.0 tried ten times and printed `t=0` again, but the line above said **NO**. Looking only at the temperature would have fooled me.

## Could I tell the difference on the wire?

I set the alarm limits to 5 and 35 °C. After a conversion I had a separate controller start an Alarm Search. With both warm thermometers, neither answered. I read `1,1`. With one thermometer at 0 °C I read `0,1`. I stopped after that first bit and its complement. Linux didn't send the alarm query.

## Check the recordings

From the repository root with Python 3.11 or later, run

```sh
python3 -B experiments/warm-pair/verify.py
```

The [offline check](verify.py) uses the standard library and the Buscraft assembler. It rebuilds all nine firmware images, checks both output enables at every sample and compares the replies with the Linux logs. I also [spoiled three copies](negative.py). In one, I made one engine let go while the other held the wire low. The wire still looked right. The check caught the missing driver.

In [recordings.zip](recordings.zip), compare `runs/old/linux/w1_slave.txt` with `runs/new/linux/w1_slave.txt`. For the one-count change, see `supplemental/old_near/linux/sysfs.log`. The [test conditions](DETAILS.md) give the other controls, all three delay corners and the limits of the simulation.

I tried the same trick with [a different driver on mainline Linux](DETAILS.md#another-driver). Two simulated DS2438s at 30 °C and 33 °C also gave me zero.
