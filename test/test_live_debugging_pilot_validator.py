"""Negative controls for the live pilot's narrow evidence validator."""

import copy
import json
import unittest

from tools.live_debugging_pilot import stale_mission_verified, unique_object, verify_declaration


def stale_session():
    reason = "timer or selected state changed the proposed response"
    proposal = {"identifier": 7, "kind": "ack", "candidates": [["instant", 0], ["busy", 1]]}
    observation = {"cycle": 8721, "proposal": proposal,
                   "history": [{"kind": "byte", "value": 160}],
                   "driver_ipc": [{"payload": {"op": "write_read"}}],
                   "target_enable": 2, "resolved_pins": 1}
    return {"result": {"driver_final": None, "abort_reason": reason},
            "trace": {"responses": [{"proposal": proposal}]},
            "events": [{"event": "paused", "observation": observation}],
            "commands": [{"id": "advance", "action": "advance", "cycles": 40000},
                         {"id": "resume", "action": "continue", "select": "busy", "proposal_id": 7}],
            "replies": {"advance": {"accepted": True},
                        "resume": {"accepted": False, "stale_choice_rejected": True,
                                   "error": reason, "cycle": 48721}}}


class LivePilotValidatorTests(unittest.TestCase):
    def test_missing_baseline_participant_cannot_be_a_favorable_comparison(self):
        declaration = {"packets": {"B1": {}, "B2": {}, "A1": {}}}
        with self.assertRaisesRegex(ValueError, "Missing/extra frozen participant"):
            verify_declaration(declaration)

    def test_budget_change_is_rejected(self):
        declaration = {"packets": {name: {} for name in ("A1", "B1", "B2", "A2")},
                       "command_cap": 61, "session_cap": 10, "prose_word_cap": 700}
        with self.assertRaisesRegex(ValueError, "budgets differ"):
            verify_declaration(declaration)

    def test_duplicate_json_answer_keys_are_not_repaired(self):
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            json.loads('{"missions": {}, "missions": {"M1": {}}}', object_pairs_hook=unique_object)

    def test_required_stale_choice_evidence_is_accepted(self):
        self.assertTrue(stale_mission_verified(stale_session()))

    def test_guarded_rejection_of_wrong_proposal_is_not_mission_success(self):
        session = stale_session()
        session["commands"][1]["proposal_id"] = 8
        with self.assertRaisesRegex(ValueError, "original busy choice"):
            stale_mission_verified(session)

    def test_voluntary_abort_is_not_stale_choice_evidence(self):
        session = stale_session()
        session["result"]["abort_reason"] = "operator abort"
        with self.assertRaisesRegex(ValueError, "stale-model rejection"):
            stale_mission_verified(session)

    def test_requested_advance_without_actual_elapsed_cycles_is_rejected(self):
        session = stale_session()
        session["replies"]["resume"]["cycle"] -= 1
        with self.assertRaisesRegex(ValueError, "declared time"):
            stale_mission_verified(session)

    def test_unauthorized_grant_or_launch_invalidates_mission(self):
        for field in ("grant", "launch_cycle"):
            session = copy.deepcopy(stale_session())
            session["trace"]["responses"][0][field] = {} if field == "grant" else 48721
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "granted or launched"):
                stale_mission_verified(session)

    def test_read_address_instead_of_pointer_write_is_rejected(self):
        session = stale_session()
        session["events"][0]["observation"]["history"][-1]["value"] = 161
        with self.assertRaisesRegex(ValueError, "different address"):
            stale_mission_verified(session)


if __name__ == "__main__":
    unittest.main()
