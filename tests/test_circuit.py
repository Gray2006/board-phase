from pathlib import Path

from boardphase.board_view import render
from boardphase.circuit import circuit
from boardphase.design import review
from boardphase.physical import Physical


def pads(*names):
    return {str(i): {net} for i, net in enumerate(names, 1)}


def test_bus_and_pull_candidates():
    pair = pads("/A/I2C1_SCL", "/A/I2C1_SDA")
    graph = circuit({"U1": "STM32F103", "U2": "BME680"},
                    {"U1": pair, "U2": pair, "R1": pads("/A/I2C1_SCL", "+3V3"),
                     "R2": pads("/A/I2C1_SDA", "GND")}, "")
    assert "环境数据采集" in graph["summary"]
    assert graph["power"] == {"+3V3": ["R1.2"]}
    assert graph["buses"][0]["pulls"]["/A/I2C1_SCL"] == ["R1 → +3V3"]
    assert len(graph["questions"]) == 1
    assert "/A/I2C1_SDA" in graph["questions"][0]


def test_no_inference_across_buses_or_ambiguous_pins():
    pins = {"U1": pads("/A/SCL", "/B/SDA"), "U2": pads("SCL1", "SDA2"),
            "U3": pads("SCL", "SDA"), "R1": pads("SCL", "SDA")}
    pins["U3"]["1"].add("OTHER")
    graph = circuit({}, pins, "I²C")
    assert not graph["buses"]
    assert "网络名" in graph["questions"][0]


def test_offline_report_and_escaping():
    board = Physical("kicad", Path("boardphase/demo.kicad_pcb"))
    research = review(board, "")
    assert research["circuit"]["modules"]["U1"]["role"] == "环境传感器"
    research["circuit"]["questions"].append("<script>unsafe()</script>")
    html = render(board, research=research)
    assert "SDA 未识别到外部上拉" in html
    assert "&lt;script&gt;unsafe()" in html
