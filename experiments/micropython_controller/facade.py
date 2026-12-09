# SPDX-License-Identifier: Apache-2.0
"""SDK-shaped transport for the MicroPython Unix process. Not RP2350 or SDK emulation.

Every public-pin sample is obtained from actual RTL via the bridge. Selection's
safe_bidir side effect is preserved. No fabricated ACK/state-machine responses.
"""
import json, sys


class Remote:
    def __init__(self, stream): self.stream, self.sequence = stream, 0
    def call(self, op, **values):
        self.sequence += 1
        message=dict(id=self.sequence,op=op,**values)
        if op=='finish':
            # The accumulated test report is much larger than any deployment
            # receipt. Stream it instead of holding both JSON text and bytes.
            class Writer:
                def __init__(self,stream):self.stream=stream
                def write(self,text):return self.stream.write(text.encode())
            json.dump(message,self.stream if sys.implementation.name=='micropython' else Writer(self.stream))
            self.stream.write(b'\n')
        else:
            self.stream.write((json.dumps(message)+'\n').encode())
        reply=json.loads(self.stream.readline())
        assert reply['id']==self.sequence
        if 'error' in reply: raise RuntimeError(reply['error'])
        return reply.get('value')


class Port:
    def __init__(self, board, name): self.board,self.name=board,name
    @property
    def value(self): return self.board.remote.call('read',name=self.name)
    @value.setter
    def value(self,value): self.board.remote.call('write',name=self.name,value=value)


class Pin:
    def __init__(self,board,index,port="ui"): self.board,self.index,self._mode,self.port,self._pull=board,index,0,port,0
    def __call__(self):
        if self.port == 'uio':
            pins = self.board.remote.call('checkpoint')
            source = 'uio_out' if pins['uio_oe'] & (1 << self.index) else 'uio_in'
            return pins[source] >> self.index & 1
        return int(self.board.ui_in.value) >> self.index & 1
    @property
    def mode(self): return self._mode
    @mode.setter
    def mode(self,value):
        self.board.remote.call('direction',port=self.port,index=self.index,value=value);self._mode=value
    @property
    def pull(self): return self._pull
    @pull.setter
    def pull(self,value):
        self.board.remote.call('pull',port=self.port,index=self.index,value=value);self._pull=value


class Pins:
    OUT=1
    IN=0
    def __init__(self,board):
        self.board=board
        for i in range(8):
            setattr(self,'ui_in%d'%i,Pin(board,i))
            setattr(self,'uio%d'%i,Pin(board,i,'uio'))
    def project_clk_driven_by_RP2(self,value): self.board.remote.call('clock_owned',value=bool(value))


class Monitor:
    monitoring=True


class Shuttle:
    def __init__(self,board):self.board=board;self.enabled=None
    def enable(self,design):
        if design is not self.board.design: raise ValueError('unknown design object')
        self.board.remote.call('select')
        self.enabled=design
        return True


class Board:
    mode=1
    def __init__(self,remote):
        self.remote=remote;self.design=object()
        self.manual_project_clock=Monitor();self.apply_configs=True;self.is_auto_clocking=False
        for name in ('ui_in','uio_in','uio_out','uo_out','uio_oe_pico'):setattr(self,name,Port(self,name))
        self.pins=Pins(self);self.shuttle=Shuttle(self)
    def reset_project(self,asserted): self.remote.call('reset',value=int(not asserted))
    def clock_project_stop(self):self.is_auto_clocking=False;self.remote.call('clock_owned',value=False)
    def clk(self,value=None):
        return self.remote.call('read',name='clk') if value is None else self.remote.call('clock',value=value)
    def rst_n(self):return self.remote.call('read',name='rst_n')
    def sleep_ms(self,ms):self.remote.call('wait',ms=ms)
