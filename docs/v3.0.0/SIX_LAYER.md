# CM5 Minima 六层布线验证

[发布基线](../v2.2.0/RELEASE.md) · [验证脚本](../../scripts/verify_six_layer.py) · [实测摘要](cm5-native.json)

## 证据范围

本地 KiCad CLI 10.0.9 实际运行。样本是公开的 CM5 Minima 六层板，故障是人为注入的。测试固定一个经过筛选的双焊盘网络，不用于估计整板布通率。未调用 AI 模型。

|场景|板与检查器|结果|
|---|---|---|
|原板副本|真实工程、原生 DRC 与原理图一致性检查|未连接 0，DRC 176 条，其中板边铜间距错误 2 条、封装庭院重叠错误 2 条，另有一致性记录 5 条|
|断线与补线|真实工程副本，移除 /CM5/PWM 的 15 段线和 2 个过孔|未连接 1 → 0，试布、最终复检、再次打开均与原板报告逐项一致，忽略日期|
|强制拒绝|另一副本另加仅限该网的 0.35 mm 最小线宽规则|接通后新增 8 条 track_width，DRC 176 → 184 → 176，回滚后恢复断线 1 条，PCB 哈希与断线基线一致，未保留候选|
|合成与模拟|tests/test_router.py 和 tests/test_six_layer.py|合成六层板的原生间距回滚、模拟判词和人工切分地平面的几何单测分开执行，均不计入真实板数量|

嘉立创 EDA 的六层内层布线仍缺真实原生验收。此前 Prompt Badge 四层结果不能外推至六层。

## 内层与地铜

按此板层叠，仅开放 F.Cu、In2.Cu、B.Cu。In1 和 In4 留作地参考，In3 不参与寻路。网格 0.1 mm，线宽与间距均为 0.13 mm，尝试预算 1。生成 B.Cu 1 段、In2.Cu 3 段、F.Cu 4 段和两枚跨六层通孔。原板框一处约 33 nm 端点偏差只在搜索模型中连接，限唯一配对且不超过 50 nm，未写回板框。

每次 DRC 使用 `--refill-zones`。另在独立副本中使用 `--save-board` 保存重铺结果并重新解析。In1、In2、In4 分别检出 1、2、1 个 GND 填充多边形。对含自接触边界的地铜用 Shapely buffer(0) 规范化，几何投影为估算值。In2 中心线 16.4971 mm，投影覆盖 15.5610 mm，未覆盖 0.9361 mm 均位于两枚过孔中心半径 0.5 mm 内。该半径仅用于此样本的回归检查，邻域外出现超过数值容差的缺口即失败。未验证阻抗、回流电流、EMI 或可投产性。候选文件保留原始铜区声明及缓存，使用时需重新铺铜。

## 复现

工程作者 pierluigi colangeli，2024。Debian 包内 `usr/share/doc/kicad-demos/copyright` 的 `Files: demos/cm5_minima/*` 条目标注 CERN-OHL-S-2.0，另见[作者项目页](https://www.hackster.io/piecol/tiny-open-source-media-streamer-with-lorawan-what-a98a93)。仓库不附带原板或改板文件。若再分发请遵守该工程许可。

在仓库根目录使用 Python 3.11+ 虚拟环境和 KiCad CLI 10.0.9，以下命令使用 Debian 工具。包如已下架可使用同一哈希的本地归档。

```bash
set -eu
python -m pip install -e '.[dev]'
work=$(mktemp -d)
curl -fL 'https://deb.debian.org/debian/pool/main/k/kicad/kicad-demos_10.0.9+dfsg-1~bpo13+1_all.deb' -o "$work/demos.deb"
echo "cce6a583e183f8a0422c5ba2911e2d199de6babb98ee804138f625bbe824855f  $work/demos.deb" | sha256sum -c -
dpkg-deb -x "$work/demos.deb" "$work/demos"
python scripts/verify_six_layer.py --project "$work/demos/usr/share/kicad/demos/cm5_minima" --out "$work/result"
python -m pytest -q tests/test_six_layer.py tests/test_router.py
```

脚本离线运行，核对 PCB、规则、工程、分层原理图、本地库及库表清单，拒绝不匹配的输入和已有输出目录。原生程序只打开副本。查看 result/summary.json、baseline.json、route/reopen.json、route/refilled 和 rollback/run/rollback-1.json。候选使用随机 UUID，跨次运行哈希可不同。字体和本地库可能影响警告数，验收比较同次运行的完整判词。失败时检查输出目录中的中间证据，不生成成功摘要。
