# BoardPhase · 板相 品牌资产

与 AGH-CGK 的 `assets/brand/` 结构保持一致，使用深墨青绿、翡翠绿、金色与浅蓝色，强调 PCB、原理图和工程复检的独立品牌身份。

| 资产 | 用途 |
| --- | --- |
| [boardphase-badge.svg](boardphase-badge.svg) | README 品牌徽章，采用分层 PCB 的简化符号 |
| [project-icon.png](project-icon.png) | 正式高清透明图标；保持确认稿原始像素，1254 × 1254 |
| [project-icon.ico](project-icon.ico) | Windows 多分辨率图标（16、24、32、48、64、128、256 px） |
| [social-preview-zh.png](social-preview-zh.png) | 中文仓库宣传图 |
| [social-preview.png](social-preview.png) | 英文仓库宣传图 |

软件包内的 [project-icon.png](../../boardphase/assets/project-icon.png) 是正式高清图标的 256 × 256 透明适配版，供 Qt 在运行时加载。Windows 打包脚本将 ICO 嵌入可执行文件和安装程序，快捷方式及卸载项使用可执行文件图标。

品牌标语：**读懂电路。设计，验证。** / **Understand circuits. Design. Verify.**

宣传图表述的是项目功能方向及工作流；实际功能适用范围、实验性能力和验证边界以项目主页及文档为准。正式图标为 PNG 原稿，未将位图封装为声称可编辑的矢量图。
