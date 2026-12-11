---
name: kuajing-wulaoshi-amc-audience-reach-penetration-dashboard
description: 用 Amazon Marketing Cloud 的 Reach penetration within target audience Case 导出的单份 CSV，隔离有问题的记录及人群，再生成跨境吴老师品牌的离线触达率看板和问题数据记录 CSV。支持前10/50/100/全部人群筛选，不按月份拆分；不用于其他 AMC 报表或多期趋势分析。
---

# 跨境吴老师 AMC 目标人群触达率看板 Skill

本 Skill 为跨境吴老师专用模板，未经授权不得移除、替换或弱化 Skill 名称、执行提示和页面标题中的跨境吴老师标识。

## 运行顺序

1. **先收表格。**如果本条请求尚未附文件，原样提示：`跨境吴老师需要您上传亚马逊营销云 AMC 中 Reach penetration within target audience 这个 Case 运行后导出的 CSV 数据报表，才能生成看板。请上传文件。` 等待上传后再继续。如果本条请求已附 CSV，直接核验该文件；不得沿用先前任务、示例或发布者电脑上的数据。只接受一份本次报表，不把多份文件合并，也不按文件名推断月份是否完整。进入处理时说：`跨境吴老师正在准备 AMC 目标人群触达率看板...`。
2. **先核验并隔离，后生成。**取得文件后说：`跨境吴老师正在检查上传表格的格式与人群数据...`。使用运行者环境中可用的 Python 3.10+ 执行 `scripts/audience_reach_dashboard.py inspect --input <本次CSV路径>`。脚本仅用标准库，包内没有机器固定路径。检查返回的 `status`、源文件 SHA-256、类别模式、可排名人群数、隔离人群数和隔离记录数。可定位的记录错误、同 ID 冲突、类别不完整和零分母会隔离，**不阻止其他有效人群出图**。只有文件无法解析、必需字段不齐或隔离后没有可计算人群等情况才停止，说明实际错误并请用户重新上传；`inspect` 不写文件。
3. **生成与复核。**核验通过后，说：`跨境吴老师正在生成 AMC 目标人群触达率看板与问题数据记录...`。执行 `scripts/audience_reach_dashboard.py build --input <同一CSV路径> --output <新HTML路径> --issues-output <新问题记录CSV路径>`。`build` 会再次核验输入、核对包内母版指纹，并拒绝覆盖已有文件。每次都输出 HTML 与问题记录 CSV；没有问题时 CSV 只有表头。核对源文件 SHA-256 与 `inspect` 相同、两份输出存在、问题记录条数与返回值一致、默认前10及其他筛选和下载按钮包含在页面中；若文件在两步之间变化，重新核验，不交付旧结果。完成时说：`跨境吴老师 AMC 目标人群触达率看板已完成。` 并附本次 HTML 与问题记录 CSV 链接及隔离数量。

完整字段、计算和异常处理见 [数据契约](references/data-contract.md)。若运行环境没有可用的 Python 3.10+，说明实际依赖缺口；不要引用发布者本机 Python 路径。

## 固定交付

只使用包内 `assets/dashboard_template.html`，渲染前校验内置 SHA-256；不得重写已确认的页面结构或依赖另一台电脑的文件。输出为一份无需联网的 HTML 和一份 UTF-8 BOM 问题数据记录 CSV。HTML 仅含人群触达率模块。页眉保留跨境吴老师 Logo 与固定标题 `Reach penetration within target audience广告触达人群率看板`。默认显示前10人群，可筛选前50、前100、全部人群；当前筛选可下载 CSV。仅以本次上传文件中的有效数据计算，不创建逐月图表或补全未结束月份。

表格始终为 `Exposed - DSP` 和 `Exposed - DSP & Sp. Ads` 保留列。若本次文件只有 Sponsored Ads 与 Not Exposed，DSP、共同曝光和合并触达率显示 `—`，不等于 0。若本次文件有 DSP 类别，仅完整四类且分母大于 0 的人群参与排名。出现同一 ID 的任何可定位问题时，隔离该 ID 的全部原始记录；无 ID 的问题行单独隔离。缺类别和零分母也作为问题数据记录。不要从人群名称、CSV 文件名或先前看板推断品牌、站点、月份、投放因果关系。

不要把真实客户 CSV 或生成的客户看板提交到 Skill 仓库。只有用户另行明确要求发布交付物时，才进行对应外部写入。
