#!/usr/bin/env python3
"""Synthetic recorder acceptance/rejection controls; no physical measurements."""
import importlib.util
import json
from pathlib import Path
import unittest
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
D = module('mcp_decoder', HERE/'decode_capture.py')
F = module('fixture', ROOT/'demo/eeprom-bringup/measurement_test.py')


def samples(clear=True, event=True, byte=None):
    bus = F.Bus()
    bus.start(); bus.byte(0x40, 0); bus.byte(0x10, 0)
    bus.start(True); bus.byte(0x41, 0); bus.byte(int(event) if byte is None else byte, 0); bus.byte(0, 1); bus.stop()
    end = len(bus.samples) + 100
    raw = bus.samples + [3] * (160000-len(bus.samples))
    decoded = D.decode_i2c(raw, 100)
    b = decoded['segments'][1]['bytes'][1]
    boundary = next(i for i in range(b['data_samples'][7]+1, b['ack_sample'])
                    if raw[i-1] & 2 and not raw[i] & 2)
    for i in range(len(raw)):
        irq = not event or (clear and i >= boundary+5) or i >= end+100
        raw[i] |= (int(i<end+100)<<2) | (int(i%10<5 and i<end+100)<<3) | \
                  (int(i>=end)<<4) | (int(irq)<<5) | \
                  (int(clear and event and b['data_samples'][0]-10 <= i <= boundary+10)<<6) | (int(i<end+100)<<7)
    return bytearray(raw), boundary, end


def export(raw, **changes):
    # Original helper supplies packing/CRC/probe metadata only; channel payload
    # is independently constructed above for this different application.
    blob=F.make_export(samples=raw, prefix=b'SYNTHETIC NOT PHYSICAL\n')
    start=blob.index(b'{'); end=blob.index(b'\n',start)
    header=json.loads(blob[start:end]); header['format']='mcp23017-measurement-v1'
    header['channel_order']=list(D.CHANNELS); header.update(changes)
    return blob[:start]+json.dumps(header).encode()+b'\n'+blob[end+1:].replace(
        b'END eeprom-measurement-v1', b'END mcp23017-measurement-v1')


def decode(raw):
    header,payload=D.parse_export(export(raw),{})
    return D.decode_samples(header,payload)


class DecoderTests(unittest.TestCase):
    def test_clear(self):
        raw,_,_=samples(); decoded=decode(raw)
        self.assertTrue(decoded['probe']['firmware_ratio_matches'])
        result=D.check_effects(decoded,raw,event=True,policy=1)
        self.assertEqual(result['clear_latency_samples'],[5])
        self.assertFalse(result['pending_before_done'])
    def test_preserve_is_still_pending(self):
        raw,_,_=samples(clear=False)
        self.assertTrue(D.check_effects(decode(raw),raw,event=True,policy=0)['pending_before_done'])
    def test_no_event(self):
        raw,_,_=samples(event=False)
        self.assertEqual(D.check_effects(decode(raw),raw,event=False,policy=1)['clear_latency_samples'],[])
    def test_wrong_data_with_correct_irq_rejected(self):
        raw,_,_=samples(byte=0x81)
        with self.assertRaises(D.MeasurementError) as caught:
            D.check_effects(decode(raw),raw,event=True,policy=1)
        self.assertEqual(caught.exception.code,'response_data')
    def rejected(self,change,code):
        raw,boundary,end=samples();change(raw,boundary,end)
        with self.assertRaises(D.MeasurementError) as caught:
            D.check_effects(decode(raw),raw,event=True,policy=1)
        self.assertEqual(caught.exception.code,code)
    def test_early_irq(self):
        def change(r,b,e):
            for i in range(b-5,b+5):r[i]|=32
        self.rejected(change,'irq_timing')
    def test_late_irq(self):
        def change(r,b,e):
            for i in range(b+5,b+9):r[i]&=~32
        self.rejected(change,'irq_timing')
    def test_extra_irq_pulse(self):
        self.rejected(lambda r,b,e:r.__setitem__(b+30,r[b+30]&~32),'extra_irq')
    def test_missing_irq(self):
        def change(r,b,e):
            for i in range(b+5,e):r[i]&=~32
        self.rejected(change,'irq_count')
    def test_policy_change(self):
        self.rejected(lambda r,b,e:r.__setitem__(b-2,r[b-2]&~64),'policy_changed')
    def test_early_reset(self):
        self.rejected(lambda r,b,e:r.__setitem__(b-2,r[b-2]&~128),'early_reset')
    def test_incomplete_bus_is_not_success(self):
        raw,_,end=samples()
        for i in range(end-130,len(raw)):raw[i]&=~2
        with self.assertRaises(D.MeasurementError):D.check_effects(decode(raw),raw,event=True,policy=1)
    def test_old_format_rejected(self):
        with self.assertRaises(D.MeasurementError):D.parse_export(F.make_export(),{})
    def test_wrong_channel_order_rejected(self):
        raw,_,_=samples()
        with self.assertRaises(D.MeasurementError):D.parse_export(export(raw,channel_order=['sda','scl','trigger','probe','done','request','ack','reset_n']),{})
    def test_crc_rejected(self):
        raw,_,_=samples()
        with self.assertRaises(D.MeasurementError):D.parse_export(export(raw,crc32='00000000'),{})
    def test_loss_rejected(self):
        raw,_,_=samples()
        with self.assertRaises(D.MeasurementError):D.parse_export(export(raw,loss_flags=1),{})
    def test_truncated_rejected(self):
        raw,_,_=samples()
        with self.assertRaises(D.MeasurementError):D.parse_export(export(raw)[:-100],{})
    def test_duplicate_export_rejected(self):
        raw,_,_=samples(); blob=export(raw)
        with self.assertRaises(D.MeasurementError):D.parse_export(blob+blob,{})

if __name__=='__main__':unittest.main()
