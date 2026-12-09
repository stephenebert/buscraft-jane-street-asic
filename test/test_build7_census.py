# SPDX-License-Identifier: Apache-2.0
"""Exercise the frozen challenge's saved traces and its rejection paths."""

from copy import deepcopy
import pytest

from experiments.build7.census import verify, draw, grade, receiver
from experiments.build7.census.external.runner import read_csv

KEY = bytes.fromhex((draw.HERE / "test-key.hex").read_text().strip())


@pytest.mark.parametrize("role", sorted(verify.run.catalogue()))
def test_stored_image(role):
    verify.verify_role(role, KEY, False)


@pytest.mark.parametrize("role", sorted(verify.run.catalogue()))
@pytest.mark.parametrize("choice", [0, 1])
def test_wrong_answer_and_bad_frame(role, choice):
    path = verify.ROOT / "tasks" / role / str(choice)
    ann = verify.read(path / "decoded.json")
    rows = read_csv(path / "gates/pins.csv")
    values = draw.values(KEY, role)
    assert not grade.check(role, ann, values[1 - choice], rows)
    assert not grade.check(role, [], values[choice], rows)
    assert not grade.check(
        role, ann + [dict(decoder=role, text="Framing error")], values[choice], rows
    )


def test_commitment():
    with pytest.raises(ValueError, match="commitment"):
        draw.values(bytes(32), "i2s")
    replies = deepcopy(draw.load("beacon.json")["responses"])
    replies[1]["signature"] = "00" * 48
    with pytest.raises(ValueError, match="signatures"):
        draw.order(replies)


def test_pxx_offline(monkeypatch, capsys):
    monkeypatch.delenv("B7_PXX1_DECODER", raising=False)
    verify.pxx()
    output = capsys.readouterr().out
    assert "SKIP PXX1 DSView Python adapter" in output
    assert "SKIP PXX1 sigrok-cli" in output
    assert "3 rejected mutations" in output


@pytest.fixture
def pxx_receipts(monkeypatch):
    monkeypatch.delenv("B7_PXX1_DECODER", raising=False)
    folder = verify.ROOT / "pxx1"
    result = verify.read(folder / "result.json")
    upstream = verify.read(folder / "upstream.json")
    receipts = {folder / "result.json": result, folder / "upstream.json": upstream}
    monkeypatch.setattr(verify, "read", lambda path: deepcopy(receipts[path]))
    return result["observations"], upstream


def test_pxx_missing_evidence(pxx_receipts):
    result, upstream = pxx_receipts
    del result["dsview"]
    del upstream["dsview"]
    with pytest.raises(ValueError, match="archived DSView"):
        verify.pxx()


def test_pxx_inconsistent_evidence(pxx_receipts):
    _, upstream = pxx_receipts
    upstream["dsview"]["decoded_bytes"] -= 1
    with pytest.raises(ValueError, match="receipts disagree"):
        verify.pxx()


def test_pxx_missing_cli_hash(pxx_receipts):
    _, upstream = pxx_receipts
    del upstream["sigrok_cli"]["vcd_sha256"]
    with pytest.raises(ValueError, match="archived sigrok-cli"):
        verify.pxx()


def test_pxx_adapter_mismatch(monkeypatch, pxx_receipts):
    result, _ = pxx_receipts
    monkeypatch.setenv("B7_PXX1_DECODER", "pd.py")

    def wrong_decoder(edges, bodies, decoder):
        assert decoder == "pd.py"
        return dict(result["dsview"], decoded_bytes=98)

    monkeypatch.setattr(verify.judge, "_external", wrong_decoder)
    with pytest.raises(ValueError, match="DSView re-decode"):
        verify.pxx()


@pytest.mark.parametrize("field", ["stdout_sha256", "vcd_sha256"])
def test_pxx_cli_mismatch(monkeypatch, pxx_receipts, tmp_path, field):
    _, upstream = pxx_receipts

    def wrong_cli(rows, directory):
        assert directory == tmp_path
        return {**upstream["sigrok_cli"], field: "0" * 64}

    monkeypatch.setattr(verify.judge, "sigrok", wrong_cli)
    with pytest.raises(ValueError, match="sigrok-cli re-decode"):
        verify.pxx(tmp_path)


def test_recovery_and_live_checksum():
    iso = verify.isolation
    evidence = iso.HERE / "evidence"
    result = iso.verify(evidence, (iso.receiver(), iso.transmitter()))
    assert result["dac_events"] == 271


def test_extra_wire_edges():
    role = "usb_signalling"
    path = verify.ROOT / "timing" / role / "nom_slow_1p08V_125C"
    rows = receiver.read_ps(path / "pins.csv")
    ann = verify.read(path / "decoded.json")
    # Add a 1 ps glitch to a copy of a recording between two receiver samples.
    # The subsequent 50 MHz samples agree, but the two changes must not move
    # more than a clock and each individual wire must retain its transitions.
    bad = list(rows)
    t, h, d, p, o = bad[8]
    bad.insert(9, (t + 1, h, d, p ^ 1, o))
    bad.insert(10, (t + 2, h, d, p, o))
    assert receiver.samples(rows) == receiver.samples(bad)
    with pytest.raises(ValueError, match="individual wire"):
        receiver.analyze(role, bad, KEY, ann)


def test_delay_corner_set():
    verify.timing(KEY, False)
