# Board adaptation provenance

`ulx3s_pll.v` retains the unchanged generated body from Project Trellis
`ecppll 1.4-82-g3afe7b5`, copyright gatecat 2018–2019. Command:

```sh
ecppll -i 25 -o 20 --internal_feedback -n ulx3s_pll \
  --clkin_name clk25 --clkout0_name clk20 -f pll-generated.v
```

Source: https://github.com/YosysHQ/prjtrellis/blob/3afe7b5/libtrellis/tools/ecppll.cpp
License: https://github.com/YosysHQ/prjtrellis/blob/3afe7b5/COPYING

Copyright (C) 2018  The Project Trellis Authors. All rights reserved.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

## Board references

The project-assigned signal map and reduced LPF use pin facts and configuration
settings from `emard/ulx3s` tag v3.1.7, commit
`cc1817d28f9d111e109465ecef8577c49e9a100f`. Unlike the v3.0.x LPF, v3.1.7 uses
J5 for Wi-Fi enable. The PCB, schematic, vendor CSV and v316 prototype LPF
are cross-checked. `board-sources.json` records URLs and SHA-256 hashes.
The original board license is retained below; project RTL does not include
the board PCB or schematic.

Copyright (c) 2016-2018 EMARD

Permission is hereby granted, free of charge, to any person obtaining a copy of this hardware, software, and associated documentation files (the "Product"), to deal in the Product without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Product, and to permit persons to whom the Product is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Product.

The logotypes "EMARD", "RADIONA" and "FER" shall remain unmodified, visible, and in the original location, shape and size on the top PCB silkscreen layer.

THE PRODUCT IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE PRODUCT OR THE USE OR OTHER DEALINGS IN THE PRODUCT.
