from boardphase.onboarding import GUIDE_KEY, STEPS


def test_guide_covers_beginner_workflow():
    assert GUIDE_KEY == "guide/v1_seen"
    assert len(STEPS) == 7
    assert [step.action for step in STEPS] == [
        "demo", "open", "design", "report", "report", "preview", "workbench"
    ]
    assert all(len(step.instructions) == 3 and step.note and step.action_label for step in STEPS)
    assert len({step.title for step in STEPS}) == len(STEPS)


def test_guide_does_not_overclaim_or_hide_limits():
    assert "教学原型" in STEPS[2].note and "复杂需求仍待支持" in STEPS[2].note
    assert "原板保持不变" in STEPS[4].note
    assert "缺模型" in STEPS[5].note and "3D不是实物照片" in STEPS[5].note
    assert "密钥" in STEPS[-1].note


def test_correction_guide_names_external_editor_and_refresh():
    assert "独立的 KiCad 编辑器" in STEPS[4].instructions[1]
    assert "复检" in STEPS[4].instructions[2]
    assert "历史报告需复检再刷新3D" in STEPS[4].note
