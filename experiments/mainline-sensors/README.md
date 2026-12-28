# Did mainline Linux give me the same readings?

Yes. I repeated the [DHT11 cache test](../dht11-live/) and the [four-thermometer test](../four-thermometers/) with [Linux at a79543c10b20](https://github.com/torvalds/linux/commit/a79543c10b2022bbe6bc557a4c2f945f3b959e9e). The guests reported 7.4.0. I used QEMU and a simulation of Buscraft. I knew what to expect from the Linux 7.3.8 runs.

## Did Linux ask again?

I had 25 °C waiting. To get it, Linux had to ask the [DHT11](../dht11-live/) for a new reading.

I let the last good reading expire and sent a reply with the right checksum and a fraction the driver rejected. The read failed. About three milliseconds later I tried again. Engine 1 watched for the start of a new request.

| Last good reading | Stock Linux on retry | New request? | After I moved one line | New request? |
|---|---:|---|---:|---|
| None | 0 °C | No | 25 °C | Yes |
| 17 °C | 17 °C | No | 25 °C | Yes |
| 31 °C | 31 °C | No | 25 °C | Yes |

The driver [saves the time before checking the format](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/iio/humidity/dht11.c#L143-L163). The [next read checks the time](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/iio/humidity/dht11.c#L190-L195). I moved the timestamp update past the format check. The bad reply still gave me an error.

For the two expired readings I added a third reply to the sensor program so the patched driver could get the 25 °C. I used the same program for both drivers in each pair. These [extra comparisons](dht/) ran on RTL.

I tried [another DHT11 reply](../dht11-alignment/). Linux reported 12 °C and 160% humidity without an error. Moving the timestamp didn't change either number.

## Which two were wrong?

I set all [four thermometers](../four-thermometers/) to −0.5 °C. Two had their low alarms on. Those two gave me the wrong answers. I swapped the limits and the errors moved.

| Driver | Alarm off | Alarm on | What the driver does |
|---|---:|---:|---|
| LM77 | −0.5 °C | 0 °C | [Divides the signed register by eight](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/hwmon/lm77.c#L68-L80) |
| LM92 | −0.5 °C | −0.437 °C | [Divides by eight before scaling to millidegrees](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/hwmon/lm92.c#L53-L74) |

On the LM77 the low alarm changes −8 to −7. Divide −7 by eight in C and you get zero. I shifted each signed word right three bits instead. Across the [two placements](four/), the drivers went from eight wrong readings in 48 to none. The pin traces matched byte for byte. Every sensor answered here. The missed acknowledgment on the LM77 is a separate problem.

## Check the recordings

From the repository root, with Git and Python 3.9 or later, run

```sh
python3 -B experiments/mainline-sensors/dht/verify.py
python3 -B experiments/mainline-sensors/four/verify.py
```

The checks use the saved Linux logs and simulated pin transitions. I made all three driver changes locally. I haven't tested a board or received upstream confirmation.
