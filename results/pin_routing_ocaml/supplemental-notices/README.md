# OCaml notice supplement

Keep this directory beside the two original OCaml evidence archives in
`results/pin_routing_ocaml/`. It adds attribution for their identical
`client/qualify-trigger` executables without modifying those archives, original
receipts, or their existing evidence manifest.

The retained executable includes OCaml 4.14.2 standard-library and Unix library
bytecode. `LICENSE.OCaml-4.14.2` is the exact upstream license, including the
LGPL-2.1 text and OCaml linking exception. `SOURCE-NOTICES.txt` preserves the
complete copyright/license headers of the 34 upstream implementation modules
identified in the executable's defined globals. The project-authored `Trigger`
and `Example` modules keep their existing Apache-2.0 terms.

`object-info.txt` is the local OCaml 4.14.2 `ocamlobjinfo` inventory of the
original executable, whose bytes were compared with both archived copies.
`manifest.json` binds that inventory, the upstream source archive and source
file/header hashes, this notice set, and both unchanged evidence archives and
executables. Every copied upstream license/header was compared with the
recorded, hash-verified OCaml 4.14.2 source archive. The `Sys` module is generated
from `stdlib/sys.ml.in`; its copyright/license header is unchanged in `sys.ml`.

This is bytecode for a separately installed `ocamlrun`; its recorded dependency
on `dllunix` is not an embedded copy of that native library. Neither the OCaml
compiler, bytecode interpreter, nor native Unix shared library is distributed
in these archives. The retained `.cmo`/`.cmi` files are project client outputs.
The project instruction images and RTL simulation products are separate from
OCaml. This supplement does not add a toolchain, alter test evidence, or claim
a new execution.
