"""Synthetic guard tests only. Real CM5 validation is an explicit offline run."""
import pytest

from scripts.verify_six_layer import cut, verify


def test_cut_exact_net():
    other = b'\t(segment\n\t\t(net 770)\n\t)\n'
    target = b'\t(segment\n\t\t(net 77)\n\t)\n'
    via = target.replace(b'segment', b'via')
    data, removed = cut(other + target + via + other)
    assert data == other * 2
    assert removed == {"segment": 1, "via": 1}
    with pytest.raises(ValueError):
        cut(other + target)


def test_refuse_unpinned_or_nested(tmp_path):
    project = tmp_path / "source"
    project.mkdir()
    with pytest.raises(ValueError, match="工程外"):
        verify(project, project / "run")
    with pytest.raises(ValueError, match="版本"):
        verify(project, tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_reference_gap_between_vias():
    from shapely import LineString, box
    from scripts.verify_six_layer import reference_gap

    ends = [(0, 0), (10, 0)]
    trace = LineString(ends)
    plane = box(0.45, -1, 9.55, 1)
    assert reference_gap(trace, plane, ends) == 0
    split = plane.difference(box(4, -2, 6, 2))
    assert reference_gap(trace, split, ends) == pytest.approx(2)
