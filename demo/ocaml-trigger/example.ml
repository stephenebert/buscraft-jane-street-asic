(* SPDX-License-Identifier: Apache-2.0 *)
(* MCP23017 interrupt-flag read: third data-bit fall in the second byte.
   The ASIC observes SDA/SCL on P0/P1 and emits the one-shot event on P2. *)
let recipe : Trigger.recipe =
  { address = 0x20; pointer = 0x0e; data_byte = 1; fall_in_byte = 3 }

let () =
  let root = ref "." and output = ref "" and python = ref "python3" in
  let runtime_image = ref None and candidate = ref None in
  let address = ref recipe.address in
  let hardware_profile = ref "legacy-v1" and engine = ref 0 in
  let pin_mapping = ref None and writable_mask = ref None in
  let options = [
    "--hardware-profile", Arg.Set_string hardware_profile, "PROFILE legacy-v1, flex-v2 or flex-v3";
    "--pin-mapping", Arg.String (fun s -> pin_mapping := Some (List.map int_of_string (String.split_on_char ',' s))), "PINS Four physical UIO indices";
    "--writable-mask", Arg.Int (fun n -> writable_mask := Some n), "MASK Writable logical pins";
    "--engine", Arg.Set_int engine, "INT Selected engine (default 0)";
    "--root", Arg.Set_string root, "PATH Repository root (default: current directory)";
    "--output", Arg.Set_string output, "PATH New evidence directory (required)";
    "--python", Arg.Set_string python, "PATH Python 3 executable";
    "--runtime-image", Arg.String (fun s -> runtime_image := Some s), "IMAGE Reuse pinned local runtime";
    "--candidate", Arg.String (fun s -> candidate := Some s), "HEX Check existing firmware";
    "--address", Arg.Set_int address, "INT Seven-bit device address (default: 0x20)";
  ] in
  Arg.parse options (fun s -> raise (Arg.Bad ("Unexpected argument: " ^ s)))
    "Qualify the MCP23017 trigger from OCaml";
  try
    if !output = "" then invalid_arg "--output is required";
    let verdict = Trigger.qualify ~python:!python ?runtime_image:!runtime_image
      ?candidate:!candidate ~hardware_profile:!hardware_profile ~engine:!engine ?pin_mapping:!pin_mapping ?writable_mask:!writable_mask ~root:!root ~output:!output
      { recipe with address = !address } in
    (match verdict with
     | Trigger.Qualified -> print_endline "OCaml: qualified firmware is ready for this bounded recipe."
     | Trigger.Rejected -> print_endline "OCaml: candidate rejected; retain its report and traces."
     | Trigger.Invalid reason -> prerr_endline ("OCaml: invalid check: " ^ reason));
    exit (Trigger.exit_code verdict)
  with
  | Invalid_argument message | Sys_error message ->
      prerr_endline ("OCaml: " ^ message); exit 2
  | Unix.Unix_error (error, operation, path) ->
      Printf.eprintf "OCaml: %s %s: %s\n" operation path (Unix.error_message error);
      exit 2
