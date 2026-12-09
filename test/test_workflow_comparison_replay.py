"""Detached public-pin replay for either workflow's serialized SPI/UART cases."""

import os
from pathlib import Path

import cocotb


def detached_replayers():
    """Install strict guards in the simulator process, never during collection.

    Pytest may collect this cocotb module beside model tests. The replay still
    refuses to start if a model was imported, and traps reference/generator use.
    """
    from tools import replay_workflow_export as consumer
    import test_programmable_output as pin_module
    import tools.uart_program as generator_module

    execution_attempts = []

    def forbidden_reference(*args, **kwargs):
        execution_attempts.append("Reference")
        raise RuntimeError("detached replay must not execute the ISA reference")

    def forbidden_generator(*args, **kwargs):
        execution_attempts.append("uart_program")
        raise RuntimeError("detached replay must not generate firmware")

    pin_module.Reference = forbidden_reference
    pin_module.uart_program = forbidden_generator
    generator_module.uart_program = forbidden_generator

    # Existing schedulers use Pins.start(..., model=False) and public pads.
    from test_spi_timing_contract import _replay as replay_spi
    from test_uart_timing_contract import _replay as replay_uart

    def guards_active():
        return {"blocked_imports": list(consumer.BLOCKED_IMPORTS),
                "import_blocker": consumer.IMPORT_BLOCKER in consumer.sys.meta_path,
                "reference_constructor": pin_module.Reference is forbidden_reference,
                "uart_generator": (pin_module.uart_program is forbidden_generator and
                                   generator_module.uart_program is forbidden_generator),
                "import_attempts": list(consumer.IMPORT_ATTEMPTS),
                "execution_attempts": list(execution_attempts)}

    return consumer, replay_spi, replay_uart, guards_active


@cocotb.test()
async def workflow_export_replay(dut):
    consumer, replay_spi, replay_uart, guards_active = detached_replayers()
    metrics_path = Path(os.environ["WORKFLOW_METRICS"])
    report = {"suite": consumer.SUITE, "status": "incomplete", "core_period_ps": consumer.CORE_PS,
              "unit_ps": consumer.UNIT_PS, "cases": [], "mismatches": []}

    def save():
        report["guards_active"] = guards_active()
        consumer.write_json(metrics_path, report)

    save()
    try:
        bundle = consumer.load_json(os.environ["WORKFLOW_BUNDLE"])
        consumer.validate_bundle(bundle, os.environ["WORKFLOW_EXPECTED_CONTRACT_SHA256"])
        report["contract_sha256"] = bundle["contract_sha256"]
        replay = replay_spi if bundle["protocol"] == "spi_echo" else replay_uart
        for index, case in enumerate(bundle["cases"], 1):
            raw = await replay(dut, case)
            verdict, mismatches = consumer.observation_mismatches(bundle["contract"], case, raw)
            raw["requirements"] = verdict
            raw["failed_requirements"] = [name for name, passed in verdict.items() if not passed]
            report["cases"].append(raw)
            report["mismatches"].extend(mismatches)
            if index % 32 == 0:
                save()
        guards = guards_active()
        consumer.need(all(guards[name] for name in ("import_blocker", "reference_constructor", "uart_generator"))
                      and not guards["import_attempts"] and not guards["execution_attempts"],
                      "detachment guards failed or forbidden code was consulted")
    except BaseException as error:
        report["exception"] = type(error).__name__ + ": " + str(error)
        save()
        raise
    report["status"] = "failed" if report["mismatches"] else "passed"
    save()
    assert not report["mismatches"], "declared pin observation differs: " + str(report["mismatches"])
