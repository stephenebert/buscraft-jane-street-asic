// SPDX-License-Identifier: Apache-2.0
// The boot ROM, unmodified Pico UF2 and rp2040js live outside this checkout.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const deps = path.resolve(process.argv[2]);
const { Simulator, USBCDC, ConsoleLogger, LogLevel } = require(path.join(deps, 'package'));
const dropAck = process.argv[3] === '--drop-ack';
const sim = new Simulator();
const mcu = sim.rp2040;
mcu.logger = new ConsoleLogger(LogLevel.Error);
const rom = fs.readFileSync(path.join(deps, 'bootrom.ts'), 'utf8').match(/0x[\da-f]{8}/gi);
if (rom.length !== 4096) throw new Error('unexpected B1 ROM size');
mcu.loadBootrom(new Uint32Array(rom.map(Number)));
const uf2 = fs.readFileSync(path.join(deps, 'pico.uf2'));
for (let i = 0; i < uf2.length; i += 512) {
    const pos = uf2.readUInt32LE(i + 12) - 0x10000000;
    const len = uf2.readUInt32LE(i + 16);
    if (uf2.readUInt32LE(i) !== 0x0a324655 || pos < 0 || len !== 256 || pos + len > 0xa0000)
        throw new Error('unexpected flash block');
    mcu.flash.set(uf2.subarray(i+32, i+32+len), pos);
}
mcu.flash.set(fs.readFileSync('littlefs.img'), 0xa0000);
const request = fs.openSync('request.fifo', 'w');
const response = fs.openSync('response.fifo', 'r');
const byte = Buffer.alloc(1);
const pins = mcu.gpio;
let steps = 0;
function exchange(n) {
    let ui = 0;
    for (let j = 0; j < 8; ++j) {
        if (!pins[j].outputEnable || pins[j+8].outputEnable)
            throw new Error('bad GPIO direction');
        ui |= Number(pins[j].outputValue) << j;
    }
    fs.writeSync(request, n + ' ' + ui + '\n');
    if (fs.readSync(response, byte) !== 1) throw new Error('ASIC disconnected');
    // Control only. The ASIC trace retains the correct ACK.
    if (dropAck) byte[0] &= ~1;
    for (let j = 0; j < 8; j++) pins[j+8].setInputValue(Boolean(byte[0] & (1<<j)));
    ++steps;
}
for (const n of [1,2,3]) {
    pins[15+n].addListener((state, before) => {
        if (state <= 1 && before <= 1) exchange(n);
    });
}
const cdc = new USBCDC(mcu.usbCtrl);
let output = '';
cdc.onSerialData = bytes => {
    output += Buffer.from(bytes).toString();

    if (/PICO (PASS|FAIL)\r?\n/.test(output)) {
        sim.stop();
        const terminal = dropAck ? 'PICO FAIL' : 'PICO PASS';
        const ok = output.includes(terminal) && (!dropAck || output.includes('AckTimeout: ACK timeout after 16'));
        process.exitCode = ok ? 0 : 1;
        console.log(output.split(/(PICO (?:PASS|FAIL))\r?\n/).slice(0,2).join('').replace(/\r/g, ''));
        fs.writeSync(request, '0 0\n');
        fs.closeSync(request);
        fs.closeSync(response);
        console.log('Exchanges', steps);
    }
};
mcu.core.PC = 0x10000000;
sim.execute();
