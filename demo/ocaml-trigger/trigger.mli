(* SPDX-License-Identifier: Apache-2.0 *)
(** Host-side access to the existing, bounded RTL recipe checker. *)
type recipe = {
  address : int;
  pointer : int;
  data_byte : int;
  fall_in_byte : int;
}

type verdict = Qualified | Rejected | Invalid of string

val qualify :
  ?python:string -> ?runtime_image:string -> ?candidate:string ->
  ?hardware_profile:string -> ?engine:int -> ?pin_mapping:int list -> ?writable_mask:int ->
  root:string -> output:string -> recipe -> verdict
(** Run [tools/qualify_trigger.py]. [output] must be new. A rejection is a
    completed behavioral check, distinct from invalid input or execution.
    Raises [Invalid_argument] for a recipe outside the supported ranges.
    The checker retains the recipe, firmware and raw observations in [output]. *)

val exit_code : verdict -> int
