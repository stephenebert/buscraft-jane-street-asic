# Buscraft experiments

| Question | Code and test conditions |
|---|---|
| Can firmware answer an unseen request? | [I²C, native SD and MDIO draw](build7/reactive/) |
| What happens when a sensor withholds a reply? | [Linux driver tests and patches](build7/driver_matrix/) and [immediate retries](build7/linux_retry/) |
| Does a sensor fault disturb the other engines? | [Four-engine timing and traffic tests](build7/under_load/) |

For other workloads, use the [results by origin](../docs/results.md). The [historical index](../docs/archive/experiments.md) covers earlier experiments.
