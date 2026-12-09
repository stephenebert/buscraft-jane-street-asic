(* SPDX-License-Identifier: Apache-2.0 *)
type recipe = {
  address : int;
  pointer : int;
  data_byte : int;
  fall_in_byte : int;
}

type verdict = Qualified | Rejected | Invalid of string

let exit_code = function Qualified -> 0 | Rejected -> 1 | Invalid _ -> 2

let validate r =
  List.iter (fun (name, value, low, high) ->
    if value < low || value > high then
      invalid_arg (Printf.sprintf "%s must be %d..%d" name low high))
    [ "address", r.address, 8, 119;
      "pointer", r.pointer, 0, 255;
      "data_byte", r.data_byte, 0, 1;
      "fall_in_byte", r.fall_in_byte, 1, 8 ]

let rec wait pid =
  try snd (Unix.waitpid [] pid)
  with Unix.Unix_error (Unix.EINTR, _, _) -> wait pid

let qualify ?(python = "python3") ?runtime_image ?candidate
    ?(hardware_profile = "legacy-v1") ?(engine = 0) ?pin_mapping ?writable_mask ~root ~output recipe =
  validate recipe;
  if not (List.mem hardware_profile ["legacy-v1"; "flex-v2"; "flex-v3"]) then
    invalid_arg "unknown hardware profile";
  if engine < 0 || engine >= (if hardware_profile = "legacy-v1" then 1 else 2) then
    invalid_arg "engine outside hardware profile";
  (match pin_mapping, writable_mask with
   | None, None -> ()
   | _ when hardware_profile <> "flex-v3" -> invalid_arg "routing requires flex-v3"
   | _ -> ());
  (match pin_mapping with
   | Some pins when List.length pins <> 4 || List.exists (fun p -> p < 0 || p > 7) pins
                    || List.length (List.sort_uniq compare pins) <> 4 ->
       invalid_arg "recipe requires four distinct physical pins 0..7"
   | _ -> ());
  (match writable_mask with
   | Some mask when mask < 0 || mask > 15 || mask land 4 = 0 ->
       invalid_arg "recipe requires writable logical event P2"
   | _ -> ());
  let path, channel = Filename.open_temp_file "protocol-recipe-" ".json" in
  Fun.protect
    ~finally:(fun () -> close_out_noerr channel; Sys.remove path)
    (fun () ->
      Printf.fprintf channel
        "{\"address\":%d,\"pointer\":%d,\"data_byte\":%d,\"fall_in_byte\":%d}\n"
        recipe.address recipe.pointer recipe.data_byte recipe.fall_in_byte;
      close_out channel;
      let option name = function None -> [] | Some value -> [name; value] in
      let argv = Array.of_list
        ([python; Filename.concat root "tools/qualify_trigger.py";
          "--recipe"; path; "--output"; output;
          "--hardware-profile"; hardware_profile; "--engine"; string_of_int engine]
         @ option "--runtime-image" runtime_image
         @ option "--candidate" candidate
         @ option "--pin-mapping" (Option.map (fun pins -> String.concat "," (List.map string_of_int pins)) pin_mapping)
         @ option "--writable-mask" (Option.map string_of_int writable_mask)) in
      (* Pass arguments directly: paths are never evaluated by a shell. *)
      let pid = Unix.create_process python argv Unix.stdin Unix.stdout Unix.stderr in
      match wait pid with
      | Unix.WEXITED 0 -> Qualified
      | Unix.WEXITED 1 -> Rejected
      | Unix.WEXITED code -> Invalid (Printf.sprintf "checker exited %d" code)
      | Unix.WSIGNALED signal | Unix.WSTOPPED signal ->
          Invalid (Printf.sprintf "checker interrupted by signal %d" signal))
