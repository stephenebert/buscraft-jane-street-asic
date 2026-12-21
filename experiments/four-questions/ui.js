// SPDX-License-Identifier: Apache-2.0
"use strict";
(() => {
  const el = id => document.getElementById(id);
  const hex = (x, n = 2) => x.toString(16).toUpperCase().padStart(n, "0");
  const bits = x => x.toString(2).padStart(8, "0");
  const inputs = Array.from({length:256}, (_, i) => i);
  const wires = inputs.slice(0, 8).reverse();
  const buttons = Array.from({length:4}, (_, i) => {
    const button = document.createElement("button");
    button.onclick = () => choose(i);
    el("rows").append(button);
    return button;
  });
  for (let i = 0; i < 32; i++) el("fault").add(new Option(String(i), i));
  let machine, cable, mask, choice, hint, right, wrong;
  const leadText = el("lead").innerHTML;
  const questionText = el("question").textContent;
  const control = 0x11000000;
  const bad = "Bits 0 and 4 flipped in the last reply. That looks exactly like swapping wires 0 and 4.";
  const how = "Reordering bits preserves parity. Inverting a fixed set changes it the same way for every byte.";

  // This is the scoreboard only. The model gets its answers from the pins.
  function expected(x) {
    let value = 0;
    for (const j of wires) {
      const n = (cable >>> (4*j)) & 15;
      value |= ((((x >>> (n & 7)) & 1) ^ (n >> 3)) << j);
    }
    return value;
  }
  function run(map, fault) {
    cable = map >>> 0;
    mask = fault >>> 0;
    choice = null;
    hint = false;
    machine = FourQuestions.play(words, cable, mask, inputs);
    right = machine.probes.length === 4 ? -1 :
      machine.probes.findIndex(([x]) => x === machine.probes[4][0]);
    wrong = machine.spi.filter((y, x) => y !== expected(x)).length;
    el("map").value = hex(cable, 8);
    el("fault").value = String(mask && mask !== control ? 31-Math.clz32(mask) : -1);
    el("choose").open = false;
    el("error").textContent = "";
    if (fault === control) {
      el("byte").value = "01";
      choice = -1;
    } else el("byte").value = "72";
    render();
  }
  function choose(i) {
    choice = i;
    render();
  }

  function render() {
    const shown = choice !== null;
    el("lead").innerHTML = mask === control ?
      "This time I connected each input straight to its own output. I flipped <strong>two bits</strong> in one reply. Can Buscraft tell?" : leadText;
    el("question").textContent = mask === control ? "What went wrong?" : questionText;
    el("none").disabled = mask === control;
    buttons.forEach(b => b.disabled = mask === control);
    const counts = hint || shown;
    buttons.forEach((b, i) => {
      const [x, y] = machine.probes[i];
      const count = bits(y).split("1").length-1;
      b.className = "row" + (shown && right === i ? " retry" : "") +
                    (choice === i && right !== i ? " missed" : "");
      b.setAttribute("aria-label", "Repeat " + hex(x) + ", reply " + hex(y) + ", " + bits(y) +
        (counts ? ", " + count + " ones" : ""));
      const cells = Array.from(bits(y), (bit, j) => {
        const changed = shown && ((y ^ expected(x)) & (128 >> j));
        return '<i class="' + (bit === "1" ? "on" : "") + (changed ? " changed" : "") + '">' + bit + '</i>';
      });
      b.innerHTML = "<span>" + hex(x) + "</span><span>" + hex(y) +
        '</span><span class="bits">' + cells.join("") + "</span><span>" +
        (counts ? count : "↻") + "</span>";
    });
    el("countLabel").textContent = counts ? "Ones" : "";
    el("none").className = shown && right === -1 ? "active" : "";
    el("hint").textContent = counts ? "How it works" : "Give me a hint";
    let lead = "", tail = "";
    if (mask === control) {
      lead = "No retry.";
      tail = bad + " All four replies still have even parity, so Buscraft never asks again.";
    } else if (shown) {
      lead = choice === right ? "You and Buscraft agree." : "Buscraft chose differently.";
      if (right === -1) tail = "All four replies have the same parity. No retry was needed.";
      else {
        const [x, y] = machine.probes[4];
        tail = hex(machine.probes[right][1]) + " was the only reply with " +
          ((bits(machine.probes[right][1]).split("1").length-1) % 2 ? "odd" : "even") +
          " parity. Buscraft sent " + hex(x) + " again and got " + hex(y) + ".";
      }
    } else if (hint) {
      lead = "Count the ones.";
      tail = "The four bytes Buscraft sent all have even parity. " + how;
    }
    if (shown && hint) tail += " The reply to 00 gives the inversions. Undo them and the other three replies spell out each input number, low bit first.";
    el("result").innerHTML = "<strong>" + lead + "</strong> " + tail;
    el("hint").hidden = hint || mask === control;
    el("byte").disabled = !shown;
    if (shown) el("byte").title = "Try a different input byte from 00 to FF";
    test();
  }

  function draw(x, y) {
    const hidden = choice === null;
    const svg = el("circuit");
    const line = v => '<path d="' + v + '" fill="none" stroke-width="1.6"/>';
    const label = (a, b, text, fill="#EAF5EF") =>
      '<text text-anchor="middle" x="' + a + '" y="' + b + '" fill="' + fill + '">' + text + '</text>';
    const ny = n => 38 + 23*(7-n);
    const col = bit => bit ? "#FFD488" : "#81AEA1";
    let paths = "", dots = "", text = label(28, 14, "IN") + label(312, 14, "OUT");
    for (const j of wires) {
      const sig = machine.signatures[j];
      const inv = sig & 1;
      const src = (sig >> 1) ^ (inv ? 7 : 0);
      const a = ny(hidden ? j : src), b = ny(j);
      const input = (x >> (hidden ? j : src)) & 1, output = (y >> j) & 1;
      const source = hidden ? j : src;
      const stroke = col(input);
      paths += '<g stroke="' + stroke + '">' +
        line('M45 ' + a + (hidden ? ' H112' : ' H81 C143 '+a+' 189 '+b+' 253 '+b+' H262')) +
        '</g><g stroke="' + col(output) + '">' + line('M' + (hidden ? 228 : 262) + ' ' + b + ' H295') + '</g>';
      if (!hidden && inv) dots += '<circle cx="262" cy="'+b+'" r="4" fill="#123832" stroke="#FFF5D2" stroke-width="2"/>';
      text += label(9, a+5, source, "#ABCBC1") + label(32, a+5, input, stroke) +
              label(308, b+5, output, col(output)) + label(331, b+5, j, "#ABCBC1");
    }
    if (hidden) dots += '<rect x="112" y="26" width="116" height="184" rx="6" fill="#204D46" stroke="#83B3A6"/>' +
      '<g font-size="42">' + label(170,132,"?") + '</g>';
    svg.innerHTML = paths + dots + text;
    svg.setAttribute("aria-label", (hidden ? "Original exchange " : "Learned wiring ") +
      hex(x) + " to " + hex(y) + (hidden ? "" : ". SRAM signatures, output 7 first, " +
      wires.map(j => hex(machine.signatures[j],1)).join(" ")));
  }
  function test() {
    const hidden = choice === null;
    el("mode").textContent = hidden ? "Second exchange  /  wiring hidden" : "Learned wiring  /  device unplugged";
    el("legend").textContent = hidden ? "The yellow lines carry a 1. Each input has one destination." :
      "A circle inverts a bit. The yellow lines carry a 1.";
    el("spi").textContent = el("i2c").textContent = "—";
    if (hidden) {
      draw(...machine.probes[1]);
      el("score").textContent = "Choose a row or “No retry” to test the replacement.";
      return;
    }
    const value = el("byte").value.trim();
    if (!/^[0-9a-f]{1,2}$/i.test(value)) {
      el("score").textContent = "Enter one or two hex digits.";
      return;
    }
    const x = parseInt(value,16);
    // Request the same byte on both sides of a real E1 image swap in the model.
    const result = FourQuestions.play(words, cable, mask, [x], [x]);
    const y = result.spi[0];
    if (machine.spi[x] !== y) throw new Error("SPI replies differed");
    draw(x, y);
    el("spi").textContent = hex(y);
    el("i2c").textContent = hex(result.i2c[0]);
    el("score").textContent = (256 - wrong) + "/256 SPI bytes match. The original would send " +
      hex(expected(x)) + " for " + hex(x) + ".";
  }
  el("byte").oninput = test;
  el("none").onclick = () => choose(-1);
  el("hint").onclick = () => { hint = true; render(); };
  el("two").onclick = () => run(0x76543210, control);
  el("shuffle").onclick = () => {
    const order = wires.slice();
    const rand = n => Math.floor(n * Math.random());
    for (let i = 7; i > 0; i--) {
      const j = rand(i+1);
      [order[i],order[j]] = [order[j],order[i]];
    }
    run(order.reduce((v,s) => v*16 + s + 8*rand(2), 0), rand(5) ? 1<<rand(32) : 0);
  };
  el("apply").onclick = () => {
    const str = el("map").value.trim();
    if (!/^[0-9a-f]{8}$/i.test(str) || new Set(Array.from(str, c => parseInt(c,16)&7)).size !== 8) {
      el("error").textContent = "Use each source exactly once, with or without inversion.";
      return;
    }
    const fault = Number(el("fault").value);
    run(parseInt(str, 16), fault < 0 ? 0 : 1<<fault);
  };
  el("reset").onclick = () => run(0x6B258F94, 1<<19);
  el("reset").click();
})();
