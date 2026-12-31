from boardphase.workspace_flow import next_step


def test_new_user_and_demo():
    assert next_step().action=="open"
    assert next_step(project=True,demo=True).action=="open"
    assert next_step(project=True).action=="check"


def test_native_errors_do_not_claim_completion():
    assert next_step(project=True,checked=True,errors=2,locatable=True).action=="locate"
    assert next_step(project=True,checked=True,errors=1,locatable=False).action=="report"
    assert next_step(project=True,checked=True,errors=1,locatable=True,located=True,kiCad=True).action=="edit"
    assert next_step(project=True,checked=True,manual_pending=True,kiCad=True).action=="recheck"
    assert next_step(project=True,checked=True,kiCad=True).action=="preview"
    assert next_step(project=True,checked=True,kiCad=False).action=="report"


def test_stale_and_candidate_states_take_priority():
    assert next_step(project=True,checked=True,errors=1,locatable=True,stale=True,manual=True).action=="recheck"
    assert next_step(project=True,checked=True,stale=True).action=="check"
    assert next_step(project=True,checked=True,candidate=True).action=="original"
