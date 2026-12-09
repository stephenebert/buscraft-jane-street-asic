"""Prevent infrastructure failures from becoming claimed mutation detections."""

from tools.check_mutations import classify_run, inspect_xml


def xml_report(tmp_path, body):
    path = tmp_path / "results.xml"
    path.write_text("<testsuites><testsuite>" + body + "</testsuite></testsuites>")
    return path


def test_filtered_skips_are_not_executed_tests(tmp_path):
    path = xml_report(tmp_path, '''
      <testcase classname="peer" name="selected" sim_time_ns="42" />
      <testcase classname="peer" name="other"><skipped /></testcase>
    ''')
    result = inspect_xml(path, ["peer.selected"])
    assert len(result) == 1 and result[0]["simulation_ns"] == 42
    assert classify_run(result, 0, False) == "passed"
    assert inspect_xml(path, ["peer.other"]) is None


def test_missing_skipped_duplicate_and_unexpected_tests_are_inconclusive(tmp_path):
    for body in (
        '',
        '<testcase classname="peer" name="selected"><skipped /></testcase>',
        '<testcase classname="peer" name="selected" />' * 2,
        '<testcase classname="peer" name="wrong" />',
        '<testcase classname="peer" name="selected" />'
        '<testcase classname="peer" name="wrong" />',
    ):
        assert inspect_xml(xml_report(tmp_path, body), ["peer.selected"]) is None


def test_assertion_detection_uses_exception_type_not_message(tmp_path):
    for kind, outcome in (("AssertionError", "detected"),
                          ("RuntimeError", "inconclusive"),
                          ("ImportError", "inconclusive"), ("", "inconclusive")):
        path = xml_report(tmp_path, f'''
          <testcase classname="peer" name="selected">
            <failure error_type="{kind}" error_msg="AssertionError mentioned here" />
          </testcase>
        ''')
        result = inspect_xml(path, ["peer.selected"])
        assert classify_run(result, 2, False) == outcome


def test_mixed_assertion_and_infrastructure_failure_is_inconclusive(tmp_path):
    path = xml_report(tmp_path, '''
      <testcase classname="peer" name="a"><failure error_type="AssertionError" /></testcase>
      <testcase classname="peer" name="b"><failure error_type="RuntimeError" /></testcase>
    ''')
    result = inspect_xml(path, ["peer.a", "peer.b"])
    assert classify_run(result, 2, False) == "inconclusive"


def test_return_code_timeout_and_missing_xml_cannot_count_as_detection(tmp_path):
    path = xml_report(tmp_path, '''
      <testcase classname="peer" name="selected"><failure error_type="AssertionError" /></testcase>
    ''')
    failed = inspect_xml(path, ["peer.selected"])
    assert classify_run(failed, 0, False) == "inconclusive"
    assert classify_run(failed, 2, True) == "inconclusive"
    assert classify_run(None, 2, False) == "inconclusive"
    assert classify_run([], 0, False) == "inconclusive"
    assert inspect_xml(tmp_path / "absent.xml", ["peer.selected"]) is None
    path.write_text("broken XML")
    assert inspect_xml(path, ["peer.selected"]) is None


def test_passing_xml_with_failed_process_is_inconclusive(tmp_path):
    path = xml_report(tmp_path, '<testcase classname="peer" name="selected" />')
    assert classify_run(inspect_xml(path, ["peer.selected"]), 2, False) == "inconclusive"
