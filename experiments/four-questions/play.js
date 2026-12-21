// SPDX-License-Identifier: Apache-2.0
// Load demo/playground/machine.js first in a browser. All four engines start
// together with their images preloaded. The model uses whole 20 ns clocks
// and omits the loader, pad delays and sub-clock offsets of the RTL fixture.
"use strict";
const FourQuestions = (() => {
  const machine = typeof Lab === "undefined" ? require("../../demo/playground/machine.js") : Lab;
  function check(ok, message) {
    if (!ok) throw new Error(message);
  }

  // Only this external peer sees the cable and fault. It responds to the
  // request observed on MOSI, including any retry chosen by the firmware.
  function teacher(cable, mask) {
    let sources = 0;
    for (let j = 0; j < 8; j++) sources |= 1 << ((cable >>> (4*j)) & 7);
    check(sources === 255, "Each source must appear once");
    const probes = [];
    let last = 8, count = 0, request = 0, response = 0, received = 0;
    let miso = 2, delay = 0;
    function observe(pins) {
      if ((last & 8) && !(pins & 8)) count = request = received = 0;
      if (!(pins & 8) && !(last & 4) && (pins & 4)) {
        if (++count <= 8) request = (request << 1) | (pins & 1);
        else received = (received << 1) | ((pins >> 1) & 1);
      }
      if ((last & 4) && !(pins & 4)) {
        if (count === 8) {
          response = probes.length < 4 ? (mask >>> (8*probes.length)) & 255 : 0;
          for (let j = 0; j < 8; j++) {
            const wire = (cable >>> (4*j)) & 15;
            response ^= (((request >> (wire & 7)) ^ (wire >> 3)) & 1) << j;
          }
        }
        if (count >= 8 && count < 16) delay = 2; // 40 ns after SCK falls
        if (count === 16) miso = 2;
      } else if (delay && --delay === 0) {
        miso = ((response >> (15-count)) & 1) << 1;
      }
      if (!(last & 8) && (pins & 8)) {
        check(count === 16 && probes.length < 5, "Bad probe framing");
        probes.push([request, received]);
      }
      last = pins;
      return miso;
    }
    return {observe, probes};
  }

  function play(images, cable, flipMask, inputs, i2cInputs = []) {
    const word32 = x => Number.isInteger(x) && x >= -0x80000000 && x <= 0xffffffff;
    check(word32(cable) && word32(flipMask), "Expected 32-bit cable and error mask");
    check(!(flipMask & (flipMask-1)) || (flipMask === 0x11000000 && cable === 0x76543210),
          "Use at most one error or the two-error control");
    const byte = x => Number.isInteger(x) && x >= 0 && x < 256;
    check(inputs.every(byte) && i2cInputs.every(byte), "Expected byte inputs");
    check(images.length === 5, "Expected four initial images and one I2C image");
    const rom = images.map(words => Array.from(words, word => ({word})));
    const state = Array.from({length:4}, () => machine.init());
    const ram = new Uint16Array(512);
    let clocks = 0, outside = 0xba, meta = 255, sync = 255;
    function pins() {
      const oe = state[0].oe | (state[1].oe << 4);
      const out = state[0].pins | (state[1].pins << 4);
      return (out & oe) | (outside & ~oe);
    }
    function tick() {
      const sample = pins();
      // Default routes ba98, fedc, 3210, 7654. E2 and E3 are input-only.
      for (let i = 0; i < 4; i++) {
        const input = (i & 1) ? sync >> 4 : sync & 15;
        machine.step(state[i], rom[i], input, (clocks & 3) === i, ram);
        if (state[i].fault) throw new Error("Engine " + i + ": " + state[i].reason);
      }
      sync = meta;
      meta = sample;
      clocks++;
    }
    const peer = teacher(cable, flipMask);
    for (let i = 0; i < 7000; i++) {
      tick();
      check(!state[1].oe && !(state[0].oe & ~13), "Unexpected drive during learning");
      outside = 0xb8 | peer.observe(pins());
    }
    check(state[0].done && peer.probes.length >= 4, "Learner did not finish");
    const signatures = Array.from(ram.slice(8,16));

    // E0 has halted. Hold its MISO low for SPI and high for I2C. From here
    // on only E1's output pin can supply a reply. No calls to the teacher.
    function hold(levels, cycles) {
      outside = levels;
      for (let i = 0; i < cycles; i++) tick();
    }
    function spiByte(x) {
      hold(0xa8, 50);
      for (let i = 7; i >= 0; i--) {
        const low = 0x28 | (((x >> i) & 1) << 4);
        hold(low, 25);
        check(!state[1].oe, "SPI drive during request");
        hold(low | 64, 25);
      }
      hold(0x28, 300); // 6 us for the workers at 50 MHz
      let y = 0;
      for (let i = 0; i < 8; i++) {
        hold(0x28, 25);
        check(state[1].oe === 2, "Missing SPI drive");
        y = (y << 1) | ((pins() >> 5) & 1);
        hold(0x68, 25);
      }
      hold(0x28, 25);
      hold(0xa8, 25);
      check(!state[1].oe, "SPI did not release MISO");
      return y;
    }
    const spi = Array.from(inputs, spiByte);

    // 50 kHz I2C, address 0x2A, write one byte, STOP, read one byte, NACK.
    function half(scl, sda) {
      hold(0x8a | (scl << 6) | (sda << 5), 500);
    }
    function bit(sda, receive) {
      half(0, sda);
      const value = (pins() >> 5) & 1;
      check(state[1].oe === (receive && !value ? 2 : 0), "I2C SDA ownership");
      half(1, sda);
      return value;
    }
    function send(x) {
      for (let i = 7; i >= 0; i--) bit((x >> i) & 1, false);
      check(bit(1, true) === 0, "Missing I2C ACK");
    }
    function start() { half(1,1); half(1,0); }
    function stop() { half(0,0); half(1,0); half(1,1); }
    function i2cByte(x) {
      start(); send(0x54); send(x); stop();
      start(); send(0x55);
      let y = 0;
      for (let i = 0; i < 8; i++) y = (y << 1) | bit(1, true);
      bit(1, false);
      stop();
      return y;
    }
    if (i2cInputs.length) {
      hold(0xea, 8);
      // Instantaneous replacement of E1 only. The SRAM and other engines live on.
      rom[1] = rom[4];
      state[1] = machine.init();
      hold(0xea, 32);
    }
    const i2c = Array.from(i2cInputs, i2cByte);
    return {probes:peer.probes, spi, i2c, signatures};
  }
  return {play};
})();
if (typeof module !== "undefined") module.exports = FourQuestions;
