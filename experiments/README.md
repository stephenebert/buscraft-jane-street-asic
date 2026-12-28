# Buscraft experiments

The [main README](../README.md) links to the experiments I describe in the paper. Most of the folders here are from earlier versions of Buscraft.

| Question | Code and test conditions |
|---|---|
| How did Linux turn 64% humidity into 160%? | [Two ways to decode the same DHT11 reply](dht11-alignment/) |
| Which two of the four thermometers gave me the wrong reading? | [What changed when I swapped the alarm limits](mainline-sensors/#which-two-were-wrong) |
| Could Linux tell which thermometer I unplugged? | [Two thermometers on one simulated wire](shared-wire/) |
| How did 21 °C and 34 °C give me 0 °C? | [Two replies and a valid checksum](warm-pair/) |
| Can firmware answer an unseen request? | [I²C, native SD and MDIO draw](build7/reactive/) |
| What happens when a sensor withholds a reply? | [Linux driver tests and patches](build7/driver_matrix/) and [immediate retries](build7/linux_retry/) |
| Does a sensor fault disturb the other engines? | [Four-engine timing and traffic tests](build7/under_load/) |

For other workloads, use the [results by origin](../docs/results.md). The [historical index](../docs/archive/experiments.md) covers earlier experiments.
